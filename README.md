# Helpdesk com IA

## Visão geral

API de um helpdesk de loja online com quatro features de IA: classificar ticket (F1), sugerir resposta (F2), gerar o relatório de temas (F3) e extrair dados do pedido (F4). A aplicação (`app/`, Python 3.12 com FastAPI) pede uma capacidade, como `classify-ticket`, a um gateway de IA (LiteLLM Proxy, configurado em `gateway/`). O gateway escolhe o modelo, guarda as chaves dos providers e aplica prazos, repetição, fallback e orçamento. F1 e F4 respondem de forma síncrona, F2 em streaming e F3 de forma assíncrona. OpenAI e Anthropic são simuladas pelo `provider-fake/`.

Quando um provider cai, as quatro features continuam respondendo com o mesmo conteúdo, só que mais devagar, porque o gateway passa para o modelo `large` do outro provider. Sem nenhum `large`, F1, F2 e F3 usam um modelo `mini`, e a F4 responde `503`, porque o `mini` erra o número do pedido e ninguém revisa a troca. Com os dois providers inteiros fora, F1, F2 e F4 respondem `503`, e o relatório da F3 termina em `failed`, com o motivo.

```mermaid
flowchart LR
    cliente["Cliente"] -->|"localhost:8000"| edge["edge<br/>nginx, corta<br/>após 30 s<br/>sem bytes"]
    edge --> app["app<br/>FastAPI"]
    tickets[("data/<br/>tickets.jsonl")] --> app
    app -->|"capacidade lógica<br/>e chave do gateway"| gateway["gateway<br/>LiteLLM Proxy"]
    gateway -->|"chaves e gasto"| db[("gateway-db<br/>Postgres")]
    gateway -->|"modelo físico<br/>e chave do provider"| fake["provider-fake<br/>OpenAI e<br/>Anthropic<br/>simuladas"]
    operador["Quem opera<br/>ou avalia"] -->|"localhost:8090/admin"| fake
```

São os cinco serviços do `compose.yaml`. Só `edge` e `provider-fake` publicam porta no host. O `gateway-db` existe porque as chaves com orçamento do LiteLLM exigem um banco ([ADR 0003](docs/adr/0003-usar-postgres-para-as-chaves-do-gateway.md)).

Em `app/`, o único componente que chama o gateway é `app/helpdesk/gateway.py`, e só `main.py`, que monta a aplicação, o importa.

## Diagnóstico da v1

A aplicação recebida tem quatro dores. Cada uma foi reproduzida com o ambiente no ar (ver [Como rodar](#como-rodar)) e os comandos abaixo, executados na raiz do repositório. Os comandos e os trechos de código valem na tag `v1-coupled`; [Tags](#tags) mostra como subi-la. O `/admin/calls` do provider simulado registra toda chamada a modelo que ele recebe, inclusive as que falham.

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

Requisitos: Docker com Compose v2 e as portas 8000 e 8090 livres. O script de métrica usa Python 3.9 ou mais novo, sem dependências. Todos os comandos deste README partem da raiz do repositório.

### Subida

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

A resposta esperada é `{"status":"ok"}`. As chaves do gateway são criadas na subida, sem passo manual.

Depois de mudar `app/`, repita o `up` acima, que reconstrói a imagem. Depois de mudar `gateway/`, o `up` não basta: siga [Troca de modelo](#troca-de-modelo).

### Tags

| Versão | O que é |
|---|---|
| `v1-coupled` | A aplicação recebida, mais a suíte de caracterização |
| `v2-decoupled` | A aplicação refatorada, atrás do gateway, com o mesmo comportamento |
| `main` | A versão final, com resiliência, governança e o modo de execução de cada feature |

Ao trocar de versão, comece do zero:

```sh
docker compose down -v
git checkout v1-coupled
cp .env.example .env
docker compose up -d --build --wait
```

O `.env` precisa ser copiado de novo porque as variáveis mudam entre versões. O `-v` apaga o banco do gateway, que guarda a senha e as chaves da subida anterior. Para voltar, repita os comandos com `git checkout main`.

### Testes de caracterização

Com a aplicação no ar:

```sh
curl -s -X POST localhost:8090/admin/reset
./tests/characterization/run.sh
```

Na `main` são 50 testes, em cerca de 40 s. **A suíte chama `/admin/reset`, que apaga o registro de `/admin/calls` e volta o provider ao modo normal.** Consulte o registro antes de rodá-la.

A suíte roda num container próprio, sem exigir Python na máquina, e testa o container que está no ar, não os arquivos de `app/`. Ela chama as quatro features pela borda e compara o status e o corpo de cada resposta com o que a aplicação recebida respondeu, gravado em `tests/characterization/cases/`. Nos erros de validação, compara o tipo, o campo, o valor recusado e, em texto curto demais, o tamanho mínimo; da mensagem, exige apenas que exista, porque o texto muda entre versões do pydantic.

A suíte é a mesma em `v1-coupled` e `v2-decoupled`, e lá leva pouco menos de dois minutos. Na `main`, ela foi atualizada para a forma de entrega nova de F2 e F3, e ganhou o relatório do mês inteiro e três casos de falha do provider.

Argumentos extras vão para o pytest. Para rodar só uma feature: `./tests/characterization/run.sh -k extraction` (ou `classification`, `reply-suggestion`, `topics-report`).

### Script de métrica

Para medir a versão atual:

```sh
python3 metrics/coupling.py app/helpdesk main
```

Para medir uma tag com o mesmo script e conferir que o CSV versionado se repete:

```sh
git worktree add ../v1 v1-coupled
python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled
git diff --exit-code metrics/results/v1-coupled.csv && echo "CSV idêntico"
git worktree remove ../v1
```

O CSV e o gráfico vão para `metrics/results/`. O [README da métrica](metrics/README.md) explica como o script lê a régua. Os testes do script estão em `metrics/test_coupling.py`, com exemplos em `metrics/fixtures/`.

## Métrica

Cada componente é um módulo de `app/helpdesk/`. Está na zona de dor o que tem A < 0,5, I < 0,5 e D ≥ 0,5: concreto e com muitos dependentes.

| Versão | Medição | Na zona de dor |
|---|---|---|
| `v1-coupled` | [CSV](metrics/results/v1-coupled.csv), [gráfico](metrics/results/v1-coupled.svg) | `config`, `llm` e `schemas` |
| `v2-decoupled` | [CSV](metrics/results/v2-decoupled.csv), [gráfico](metrics/results/v2-decoupled.svg) | `schemas` |
| `main` | [CSV](metrics/results/main.csv), [gráfico](metrics/results/main.svg) | `schemas` |

Valores de D:

| Componente | `v1-coupled` | `v2-decoupled` | `main` |
|---|---|---|---|
| `config` | **1,00** | não existe | não existe |
| `llm` | **0,80** | não existe | não existe |
| `schemas` | **1,00** | **1,00** | **1,00** |
| `ports` | não existe | 0,14 | 0,22 |
| `gateway` | não existe | 0,50 | 0,50 |
| `jobs` | não existe | não existe | 0,33 |
| `classification`, `extraction`, `suggestion` | 0,25 | 0,33 | 0,33 |
| `report` | 0,20 | 0,33 | 0,33 |
| `tickets` | 0,50 | 0,33 | 0,33 |
| `main` | 0,00 | 0,00 | 0,00 |

- **Da v1 para a v2, `config` e `llm` saíram do gráfico.** Eles juntavam o que mais muda (modelos, credenciais e SDKs), e as quatro features dependiam dos dois. Modelos e credenciais foram para o serviço `gateway`, e a chamada ao modelo, para o componente `gateway`. No lugar deles, o ponto mais usado passou a ser `ports`, um contrato, perto da Main Sequence.
- **O D das features subiu**, embora a estrutura tenha melhorado. Elas perderam dependências, o que reduz I, e continuam concretas. O ganho está em de quem dependem, e isso o D não mostra.
- **Da v2 para a `main`, entrou `jobs`**, que guarda o estado da F3. O A de `ports` caiu de 1,00 para 0,67 porque o contrato ganhou uma exceção, `ModelUnavailable`.
- **`gateway` está na fronteira**, com I = 0,50 e um único dependente, `main`. Um segundo dependente o poria na zona de dor.

**Exceção declarada:** só `schemas`, estável por natureza. São tipos de valor do contrato, sem comportamento, que só mudam quando o contrato muda. A justificativa está no [ADR 0008](docs/adr/0008-ler-a-metrica-com-schemas-como-excecao.md), e o caminho da refatoração, no [plano](docs/refactoring-plan.md).

## Tabela de capacidades

| Capacidade | Feature | Primário | Fallback técnico | Modelo fraco | Máximo de tentativas por destino |
|---|---|---|---|---|---|
| `classify-ticket` | F1 Classificar | `gpt-fake-large` | `claude-fake-large` | aceita, `gpt-fake-mini` | 2 |
| `suggest-reply` | F2 Sugerir | `claude-fake-large` | `gpt-fake-large` | aceita, `claude-fake-mini` | 2 |
| `topics-report` | F3 Relatório | `claude-fake-large` | `gpt-fake-large` | aceita, `claude-fake-mini` | 2 por lote |
| `extract-order` | F4 Extrair | `gpt-fake-large` | `claude-fake-large` | **não aceita** | 2 |

O máximo de **2 tentativas por destino** vale para o primário, o fallback técnico e o modelo fraco. A segunda só acontece quando a primeira devolve `500`. Com `429` ou travamento é uma tentativa, e o gateway segue para o próximo destino. Só o gateway repete; o cliente da aplicação usa zero retries.

O mapeamento está em `gateway/config.yaml`. O motivo de dividir os primários entre os providers está no [ADR 0004](docs/adr/0004-pedir-capacidades-logicas.md).

## Tabela de fallback

Sem nenhum modelo `large` disponível, com os dois em `error_500`:

| Feature | Status | Resposta |
|---|---|---|
| F1 Classificar | `200`, em 4,92 s | Classificação completa, pelo `gpt-fake-mini` |
| F2 Sugerir | `200`, primeiro texto em 5,13 s | Sugestão mais curta, em streaming até o evento `end`, pelo `claude-fake-mini` |
| F3 Relatório | `202`, depois `303`, com o relatório do mês pronto em 9,07 s | Relatório completo, pelo `claude-fake-mini` |
| F4 Extrair | **`503`**, em 5,13 s | Erro explícito, sem chamar nenhum `mini` |

Com os dois providers inteiros em `error_500`, não resta destino:

| Feature | Status | Resposta |
|---|---|---|
| F1 Classificar | `503`, em 7,93 s | Erro explícito |
| F2 Sugerir | `503`, em 6,54 s | Erro explícito, em JSON, antes de o streaming começar |
| F3 Relatório | `202`; depois a consulta responde `200` com `failed`, em 6,72 s | `{"state":"failed","reason":"Serviço de IA indisponível no momento. Tente novamente."}` |
| F4 Extrair | `503`, em 4,40 s | Erro explícito |

O corpo do `503` é sempre `{"detail":"Serviço de IA indisponível no momento. Tente novamente."}`.

A decisão sobre o `mini` veio da comparação com o `large`: nenhuma diferença em F1 e F3, textos mais curtos na F2 e dados errados ou ausentes em 30,7% das extrações da F4. Os números e o motivo de cada feature estão no [ADR 0006](docs/adr/0006-definir-fallback-por-feature.md).

### Como simular falhas

O provider simulado falha sob comando. Defina as funções uma vez no terminal:

```sh
falhar() {
  curl -s -o /dev/null -X POST localhost:8090/admin/failures -H "Content-Type: application/json" -d "$1"
}

observar() {
  for rota in classification reply-suggestion extraction; do
    curl -s -o /dev/null -w "$rota status=%{http_code} primeiro_byte=%{time_starttransfer}s total=%{time_total}s\n" \
      -X POST "localhost:8000/tickets/$rota" -H "Content-Type: application/json" \
      -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
  done
  consulta=$(curl -s -D - -o /dev/null -X POST localhost:8000/reports/topics \
    -H "Content-Type: application/json" -d '{"start": "2026-08-01", "end": "2026-08-31"}' \
    | tr -d '\r' | awk 'tolower($1) == "location:" {print $2}')
  while curl -s "localhost:8000$consulta" | grep -qE '"state":"(pending|running)"'; do sleep 2; done
  curl -s -L "localhost:8000$consulta"
  echo
}

tentativas() {
  curl -s "localhost:8090/admin/calls?last=5000" | grep -oE '"(model|task|status)":[^,]*' \
    | paste -d ' ' - - - | sort | uniq -c
}
```

Com os dois modelos `large` fora:

```sh
curl -s -X POST localhost:8090/admin/reset
falhar '{"provider": "openai", "model": "gpt-fake-large", "mode": "error_500"}'
falhar '{"provider": "anthropic", "model": "claude-fake-large", "mode": "error_500"}'
observar
tentativas
curl -s -X POST localhost:8090/admin/reset
```

`observar` pede as quatro features e espera o relatório terminar. `tentativas` conta as chamadas que chegaram ao provider, por modelo, tarefa e status. O relatório do mês tem 34 lotes, e cada um é uma chamada.

Para os outros cenários, espere cerca de 5 s e troque as linhas `falhar`. A espera existe porque, quando o relatório termina em `failed`, o gateway ainda conclui algumas chamadas, que apareceriam no registro do cenário seguinte.

| Cenário | Comandos |
|---|---|
| Um provider fora | `falhar '{"provider": "openai", "mode": "error_500"}'` |
| Os dois providers inteiros fora | O comando acima e `falhar '{"provider": "anthropic", "mode": "error_500"}'` |
| Um provider travado | `falhar '{"provider": "openai", "mode": "timeout"}'` |
| Falha no meio do texto da F2 | `falhar '{"provider": "anthropic", "mode": "midstream_error"}'` |

O primário de F1 e F4 está em `openai`; o de F2 e F3, em `anthropic`. Medido com o primário de cada feature em falha, sempre com sucesso pelo outro provider:

| Primário em | F1 e F4 | F2, primeiro texto | F3, relatório do mês | Tentativas: primário / equivalente |
|---|---|---|---|---|
| `error_500` | cerca de 3,7 s | 3,14 s | 14,22 s | 2 / 1 |
| `timeout` | 5,17 s | 4,89 s | 23,77 s | 1 / 1 |

Na F3, as tentativas são por lote. Para conferir que a borda não encerrou nenhuma requisição, este comando deve responder `0`:

```sh
docker compose logs edge | grep -c ' 504 '
```

## Fluxos

| Feature | Modo | Por quê | Medido pela borda, em modo normal |
|---|---|---|---|
| F1 Classificar | Síncrono | O cliente espera na tela, e a saída curta cabe no limite de 3 s | completa em 1,13 s |
| F2 Sugerir | Streaming (SSE) | O atendente lê enquanto o texto chega | primeiro texto em 0,87 a 0,89 s; completa em cerca de 18,4 s |
| F3 Relatório | Assíncrono | Ninguém fica esperando, e o painel não expõe callback | aceite em 0,003 s; relatório do mês em 10,35 s |
| F4 Extrair | Síncrono | A automação só age com os campos completos | completa em 1,09 s |

A justificativa de cada modo está no [ADR 0005](docs/adr/0005-definir-modo-de-execucao-por-feature.md). Entrada inválida recebe `422` nas quatro features.

### F1 Classificar ticket

```sh
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

A resposta é `200` com `ticket_id`, `category` e `priority`, ou `503` se nenhum destino atender. O prazo total é de 14 s.

### F2 Sugerir resposta

O `-N` desliga o buffer do `curl`, e o texto aparece à medida que chega:

```sh
curl -N -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

A resposta é `200` com `Content-Type: text/event-stream`. Cada evento termina com uma linha em branco:

| Evento | Conteúdo | Quando |
|---|---|---|
| sem nome | `data: {"chunk": "..."}` | A cada trecho. A sugestão é a junção dos trechos, na ordem |
| `end` | `data: {"ticket_id": "TK-00042"}` | O texto está completo |
| `error` | `data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}` | A geração falhou depois de começar. O stream termina em seguida |

O `200` só sai junto com o primeiro texto. Uma falha antes disso ainda passa pelo fallback e, se nenhum destino atender, vira `503`. Depois do primeiro texto não há fallback, porque emendar outro modelo misturaria duas respostas. Por isso o cliente precisa tratar o evento `error`, mesmo com status `200`.

### F3 Relatório de temas

Primeiro, peça o relatório. O endereço de consulta vem no cabeçalho `Location`:

```sh
curl -s -D pedido.txt -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
cat pedido.txt
consulta=$(tr -d '\r' < pedido.txt | awk 'tolower($1) == "location:" {print $2}')
rm pedido.txt
```

Depois, consulte o estado. Repita até a resposta passar de `200` para `303`:

```sh
curl -s -i "localhost:8000$consulta"
```

Com o `303`, busque o relatório. O `-L` segue o `Location` até o resultado:

```sh
curl -s -L "localhost:8000$consulta"
```

| Etapa | Resposta |
|---|---|
| `POST /reports/topics` | `202` sem corpo, com `Location: /reports/topics/status/<id>` e `Retry-After: 5` |
| `GET /reports/topics/status/<id>`, antes de começar | `200` com `{"state":"pending"}` |
| em andamento | `200` com `{"state":"running","progress":"1800/5000"}`, em tickets processados |
| em falha | `200` com `{"state":"failed","reason":"..."}` |
| pronto | `303` com `Location: /reports/topics/<id>` |
| `GET /reports/topics/<id>` | `200` com `start`, `end`, `total_tickets` e `topics`; `404` se ainda não estiver pronto ou se a tarefa falhou |

**`reason` é o campo que traz o motivo da falha, em texto.** Ele só aparece em `failed`, e pode indicar que o serviço de IA está indisponível, que o prazo da tarefa terminou ou que houve uma falha inesperada. O prazo da tarefa é de 55 s, então ela não fica presa em `running`. Se um lote falha em todos os destinos, o relatório inteiro falha, porque um resultado parcial não cobriria o período pedido.

O estado fica na memória da aplicação. Se ela reiniciar, o id antigo responde `404`, e é preciso pedir o relatório de novo.

### F4 Extrair dados do pedido

```sh
curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

A resposta é `200` com `ticket_id`, `order_number` e `product`, com `null` no que o ticket não cita, ou `503` se nenhum `large` atender. O prazo total é de 14 s.

## Troca de modelo

O arquivo é `gateway/config.yaml`. Na lista `model_list`, cada capacidade tem uma linha `litellm_params`, e o nome depois de `*` é o modelo físico. O preço acompanha o modelo.

**Se o novo primário for do outro provider, troque também a linha `-alt`.** Sem isso, o primário e o fallback técnico ficam no mesmo provider, e a queda dele derruba os dois. Para levar a F1 da OpenAI para a Anthropic, as linhas ficam assim:

```yaml
  - model_name: classify-ticket
    litellm_params: {<<: *claude-fake-large, timeout: 4}
  - model_name: classify-ticket-alt
    litellm_params: {<<: *gpt-fake-large, timeout: 4}
```

O comando abaixo faz essa edição:

```sh
sed -i.bak -e '/model_name: classify-ticket$/{n;s/gpt-fake-large/claude-fake-large/;}' \
  -e '/model_name: classify-ticket-alt$/{n;s/claude-fake-large/gpt-fake-large/;}' gateway/config.yaml
rm gateway/config.yaml.bak
```

Para aplicar, reinicie só o gateway:

```sh
docker compose restart gateway
docker compose up -d --wait gateway
```

É o `restart` que aplica a mudança. **`docker compose up` sozinho não aplica**, porque o Compose não percebe mudança no conteúdo do arquivo; aqui ele só espera o gateway ficar saudável.

Para conferir, faça uma chamada e veja o modelo que atendeu e o horário em que o `app` iniciou, que é o mesmo de antes da troca:

```sh
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
curl -s "localhost:8090/admin/calls?last=1"
docker inspect -f '{{.State.StartedAt}}' "$(docker compose ps -q app)"
```

O registro passa de `gpt-fake-large` para `claude-fake-large`. Para desfazer:

```sh
git checkout -- gateway/config.yaml
docker compose restart gateway
docker compose up -d --wait gateway
```

## Roteiro de governança

O gateway tem três chaves, criadas por `gateway/create_keys.py`:

| Chave | Uso | Limite |
|---|---|---|
| `GATEWAY_APP_KEY` | A aplicação | US$ 100 por mês |
| `GATEWAY_DEMO_BUDGET_KEY` | Este roteiro | Orçamento de US$ 0,0001 |
| `GATEWAY_DEMO_LIMIT_KEY` | Este roteiro | 2 requisições por minuto |

As duas chaves de demonstração permitem ver as recusas sem parar o helpdesk. O pedido vai direto ao gateway e, como ele não publica porta no host, o `curl` roda no container da borda. O reinício no começo zera o gasto e o contador de demonstração, e por isso o roteiro pode ser repetido.

```sh
docker compose restart gateway
docker compose up -d --wait gateway
curl -s -X POST localhost:8090/admin/reset
. ./.env

chamadas() {
  echo "chamadas no provider: $(curl -s "localhost:8090/admin/calls?last=5000" | grep -o '"id"' | wc -l)"
}

pedir() {
  docker compose exec -T edge curl -s -w '\nHTTP %{http_code}\n' http://gateway:4000/v1/chat/completions \
    -H "Authorization: Bearer $1" -H "Content-Type: application/json" \
    -d '{"model": "classify-ticket", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido #481516 não chegou"}]}' \
    < /dev/null
  chamadas
}
```

Recusa por orçamento:

```sh
chamadas
pedir "$GATEWAY_DEMO_BUDGET_KEY"
pedir "$GATEWAY_DEMO_BUDGET_KEY"
```

Recusa por limite de requisições, com os três pedidos no mesmo minuto:

```sh
chamadas
pedir "$GATEWAY_DEMO_LIMIT_KEY"
pedir "$GATEWAY_DEMO_LIMIT_KEY"
pedir "$GATEWAY_DEMO_LIMIT_KEY"
```

| Pedido | Resposta | Chamadas no provider, antes e depois |
|---|---|---|
| Orçamento, 1º | `200` | 0 e 1 |
| Orçamento, 2º | **`429`**, com `budget_exceeded` | **1 e 1** |
| Limite, 1º | `200` | 1 e 2 |
| Limite, 2º | `200` | 2 e 3 |
| Limite, 3º | **`429`**, com `Rate limit exceeded` | **3 e 3** |

O primeiro pedido de orçamento passa porque o gateway compara com o teto o gasto já feito, que ainda é zero. Os US$ 100 da chave da aplicação não foram esgotados em teste: a recusa foi medida com a chave de demonstração, que usa o mesmo mecanismo. O motivo de cada limite está no [ADR 0007](docs/adr/0007-governar-chaves-orcamentos-e-limites.md).

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-limitar-gasto-mensal-com-ia.md) | corporativa | Teto de US$ 100 por mês com IA, cerca do dobro do uso estimado |
| [0002](docs/adr/0002-colocar-litellm-entre-aplicacao-e-providers.md) | solução | LiteLLM Proxy entre a aplicação e os providers |
| [0003](docs/adr/0003-usar-postgres-para-as-chaves-do-gateway.md) | solução | Postgres dedicado, exigido pelas chaves com orçamento |
| [0004](docs/adr/0004-pedir-capacidades-logicas.md) | solução | Uma capacidade lógica por feature, com primários divididos entre os providers |
| [0005](docs/adr/0005-definir-modo-de-execucao-por-feature.md) | solução | F1 e F4 síncronas, F2 em streaming e F3 assíncrona |
| [0006](docs/adr/0006-definir-fallback-por-feature.md) | solução | Fallback técnico em todas; modelo fraco em F1, F2 e F3, mas não na F4 |
| [0007](docs/adr/0007-governar-chaves-orcamentos-e-limites.md) | solução | Uma chave com orçamento para a aplicação e duas para demonstrar as recusas |
| [0008](docs/adr/0008-ler-a-metrica-com-schemas-como-excecao.md) | software | `schemas` como única exceção da métrica, e só `main` importa `gateway` |
