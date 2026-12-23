# Helpdesk com IA

API de um helpdesk de loja online com quatro features de IA: classificar ticket, sugerir resposta, extrair dados do pedido e gerar o relatório de temas. A aplicação (`app/`, Python 3.12 com FastAPI) pede capacidades a um gateway de IA (LiteLLM, configurado em `gateway/`), que escolhe o modelo e guarda as chaves da OpenAI e da Anthropic. Aqui os dois providers são simulados pelo `provider-fake/`, e todo acesso à API passa pela borda, um nginx em `http://localhost:8000`.

## Diagnóstico da v1

A aplicação recebida tem quatro dores. Cada uma foi reproduzida com o ambiente no ar (ver [Como rodar](#como-rodar)) e os comandos abaixo, executados na raiz do repositório. Os comandos e os trechos de código valem na tag `v1-coupled`. O `/admin/calls` do provider simulado registra toda chamada a modelo que ele recebe, inclusive as que falham.

| Dor | Observado | Causa em `app/helpdesk/` |
|---|---|---|
| O relatório do mês não chega | `504` em 30,0 s; 30 das 34 chamadas são feitas depois do `504` | `report.py`, `topics` |
| A sugestão deixa o atendente sem ver nada | primeiro byte em 15,97 s, junto com o último | `suggestion.py`, `suggest`; `llm.py`, `call_anthropic` |
| Um provider fora do ar para parte do helpdesk | duas das quatro features respondem `500`; com o provider travado, `504` em 30,0 s | `config.py`; `llm.py`, `call_openai` e `call_anthropic` |
| Trocar um modelo exige reconstruir a aplicação | reiniciar o container mantém o modelo antigo; só a imagem nova o troca | `config.py`; `app/Dockerfile` |

### 1. O relatório do mês não chega

```sh
curl -s -X POST localhost:8090/admin/reset
curl -s -o /dev/null -w 'status=%{http_code} tempo=%{time_total}s\n' \
  -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
curl -s "localhost:8090/admin/calls?last=5000" | grep -o '"task":"topics"' | wc -l
sleep 330
curl -s "localhost:8090/admin/calls?last=5000" | grep -o '"task":"topics"' | wc -l
curl -s "localhost:8090/admin/calls?last=1"
```

Observado:

- `status=504 tempo=30.005012s`.
- No momento do `504`, 4 chamadas `topics` registradas. Ao final da espera, 34, todas com status `200`.
- A última chamada começou 323 s depois da primeira e levou 8,7 s: a aplicação trabalhou por mais 5 minutos num relatório que ninguém recebeu. Pelos tokens registrados e pelos preços do provider, as 34 chamadas custaram US$ 0,85.

Causa: `topics`, em `report.py`, divide os 5.000 tickets em lotes de 150 e chama o modelo para um lote de cada vez, dentro da própria requisição. Cada lote leva cerca de 10 s.

```python
for first in range(0, len(selected), config.TICKETS_PER_CALL):
    batch = selected[first:first + config.TICKETS_PER_CALL]
    content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
    answer = llm.parse_json(llm.call_anthropic(config.REPORT_MODEL, "topics", content))
```

Nenhum byte sai antes do último lote, e a borda encerra a requisição após 30 s de silêncio (`proxy_read_timeout`, em `edge/nginx.conf`). O `504` não interrompe o laço, que segue consumindo tokens.

### 2. A sugestão de resposta deixa o atendente esperando

```sh
curl -s -X POST localhost:8090/admin/reset
curl -s -o /dev/null -w 'status=%{http_code} primeiro_byte=%{time_starttransfer}s total=%{time_total}s\n' \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
curl -s "localhost:8090/admin/calls?last=1"
```

Observado:

- `status=200 primeiro_byte=15.970792s total=15.970985s`: 16 segundos de tela parada, e o texto chega inteiro de uma vez.
- No registro, uma chamada `suggest` ao `claude-fake-large` com `"stream":false`, `"output_tokens":606` e `"duration_ms":15960`. Quase todo o tempo é geração de texto.

Causa: `call_anthropic`, em `llm.py`, pede a resposta sem streaming e só retorna com o texto completo. `suggest`, em `suggestion.py`, espera esse retorno para montar o JSON.

```python
response = anthropic_client.messages.create(
    model=model,
    max_tokens=config.MAX_OUTPUT_TOKENS,
    messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
)
return response.content[0].text
```

### 3. Um provider fora do ar para parte do helpdesk

Com o provider `openai` respondendo erro:

```sh
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "openai", "mode": "error_500"}'

for rota in classification extraction reply-suggestion; do
  curl -s -o /dev/null -w "$rota status=%{http_code} tempo=%{time_total}s\n" \
    -X POST localhost:8000/tickets/$rota -H "Content-Type: application/json" \
    -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
done
curl -s -o /dev/null -w 'topics status=%{http_code} tempo=%{time_total}s\n' \
  -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-01"}'
curl -s localhost:8090/admin/calls | grep -oE '"(model|task|status)":[^,]*' | paste -d ' ' - - -
```

| Feature | `openai` em `error_500` | `anthropic` em `error_500` |
|---|---|---|
| Classificação | **`500` em 1,37 s** | `200` em 1,10 s |
| Extração | **`500` em 1,22 s** | `200` em 1,08 s |
| Sugestão | `200` em 15,97 s | **`500` em 1,39 s** |
| Relatório de um dia | `200` em 9,83 s | **`500` em 1,32 s** |

A segunda coluna vem dos mesmos comandos com `"provider": "anthropic"`. No registro, cada requisição que falhou aparece como três chamadas com status `500`, todas ao mesmo modelo. Nenhuma foi para o outro provider.

Com o provider `openai` travado, isto é, aceitando a conexão sem responder:

```sh
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "openai", "mode": "timeout"}'
curl -s -o /dev/null -w 'status=%{http_code} tempo=%{time_total}s\n' \
  -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
curl -s localhost:8090/admin/calls
curl -s -X POST localhost:8090/admin/reset
```

Observado: `status=504 tempo=30.039309s`. O registro mostra uma única chamada, com `"duration_ms":null`: ela ainda estava aberta quando a borda desistiu.

Causa: `config.py` prende cada feature a um modelo de um único provider, e os clientes de `llm.py` são criados sem timeout, sem política de retry e sem destino alternativo.

```python
# config.py
CLASSIFICATION_MODEL = "gpt-fake-large"
EXTRACTION_MODEL = "gpt-fake-large"
SUGGESTION_MODEL = "claude-fake-large"
REPORT_MODEL = "claude-fake-large"

# llm.py
openai_client = OpenAI(api_key=config.OPENAI_API_KEY, base_url=config.OPENAI_BASE_URL)
anthropic_client = Anthropic(api_key=config.ANTHROPIC_API_KEY, base_url=config.ANTHROPIC_BASE_URL)
```

Valem então os padrões dos SDKs: 2 retries, que explicam as três chamadas, e timeout de 600 s, vinte vezes a paciência da borda. Nenhuma função trata a exceção do SDK, que chega ao cliente como `500`.

### 4. Trocar um modelo exige reconstruir a aplicação

O roteiro troca o modelo da classificação para `gpt-fake-mini` e desfaz a troca no final. Passo 1, antes da troca:

```sh
classificar() {
  curl -s -o /dev/null -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
    -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
  curl -s "localhost:8090/admin/calls?last=1" | grep -o '"model":"[^"]*"'
}

classificar
```

Passo 2, altera o código e reinicia o container:

```sh
sed -i.bak '/^CLASSIFICATION_MODEL/s/large/mini/' app/helpdesk/config.py && rm app/helpdesk/config.py.bak
docker compose restart app && docker compose up -d --wait
classificar
```

Passo 3, reconstrói a imagem:

```sh
docker compose up -d --build --wait app
classificar
```

Passo 4, desfaz a alteração:

```sh
git checkout -- app/helpdesk/config.py
docker compose up -d --build --wait app
classificar
```

| Passo | Modelo em `/admin/calls` |
|---|---|
| 1. Antes | `gpt-fake-large` |
| 2. Código alterado e container reiniciado | `gpt-fake-large` |
| 3. Imagem reconstruída | `gpt-fake-mini` |
| 4. Alteração desfeita e imagem reconstruída | `gpt-fake-large` |

Causa: o nome do modelo é uma constante em `config.py`, e o `app/Dockerfile` copia o código para dentro da imagem. O container reiniciado continua com a cópia antiga.

```python
CLASSIFICATION_MODEL = "gpt-fake-large"   # app/helpdesk/config.py
```

```dockerfile
COPY helpdesk ./helpdesk
```

## Como rodar

Requisitos: Docker com Compose v2 e as portas 8000 e 8090 livres.

### Subida

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

A resposta esperada é `{"status":"ok"}`.

Depois de mudar a configuração em `gateway/`, rode `docker compose restart gateway` e, em seguida, `docker compose up -d --wait`. O `up` sozinho não reinicia o gateway, porque o Compose não percebe mudança no conteúdo desses arquivos.

### Testes de caracterização

Com a aplicação no ar e o provider simulado em modo normal (`curl -s -X POST localhost:8090/admin/reset`):

```sh
./tests/characterization/run.sh
```

A suíte testa o container que está no ar, não os arquivos de `app/`. Depois de mudar `app/`, rode `docker compose up -d --build --wait` antes dela. Depois de trocar de tag, comece do zero: `docker compose down -v`, `cp .env.example .env` e o mesmo `up`, porque as variáveis mudam entre versões e o banco do gateway guarda a senha e as chaves da subida anterior.

A suíte roda num container próprio, sem exigir Python na máquina, e leva pouco menos de dois minutos, quase todo de latência do provider. Ela chama as quatro features pela borda e compara o status e o corpo de cada resposta com o que a aplicação recebida respondeu, gravado em `tests/characterization/cases/`. Nos erros de validação, compara o tipo, o campo, o valor recusado e, em texto curto demais, o tamanho mínimo; da mensagem, exige apenas que exista, porque o texto muda entre versões do pydantic.

Um dos casos verifica também que uma classificação enviada durante uma sugestão termina antes dela.

O comportamento em falha do provider está fora da suíte. Na v1 a resposta é um `500` genérico, e fixá-la proibiria a melhoria que a refatoração busca.

Argumentos extras vão para o pytest. Para rodar só uma feature: `./tests/characterization/run.sh -k extraction` (ou `classification`, `reply-suggestion`, `topics-report`).

Se a aplicação não estiver no ar, a suíte para antes do primeiro caso e diz o motivo.
