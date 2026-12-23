# 0006. Definir a política de fallback de cada feature

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

Na aplicação recebida, com um provider em `error_500`, as duas features que dependem dele respondem `500`. Com o provider travado, a borda responde `504`.

Há dois tipos de fallback. O **técnico** troca de provider e mantém a qualidade, porque os dois `large` dão a mesma saída ([ADR 0004](0004-pedir-capacidades-logicas.md)). O **com modelo fraco** troca qualidade por disponibilidade, e a pergunta é de produto: para quem consome a feature, uma resposta pior é melhor que nenhuma?

A comparação entre `mini` e `large` foi feita chamando o provider simulado diretamente:

| Tarefa | Casos | Saídas do `mini` diferentes do `large` | Mediana `large` / `mini` |
|---|---|---|---|
| `classify` | 5.000 tickets | 0 | 1,10 s / 0,38 s |
| `suggest` | 100 tickets | 100: texto mais curto, sem orientação ausente | 16,0 s / 2,1 s |
| `topics` | 34 lotes do mês | 0 | 9,84 s / 2,72 s |
| `extract` | 5.000 tickets | 1.533 (30,7%): dados errados ou ausentes | 1,08 s / 0,38 s |

## Opções consideradas

1. Só fallback técnico: sem `large`, toda feature falha.
2. Fallback com modelo fraco em todas as features.
3. Fallback técnico em todas, e modelo fraco decidido por feature.

## Decisão

Opção 3. **F1, F2 e F3 aceitam o `mini`. A F4 falha com `503`.**

### Regras comuns

- **Ordem:** primário, equivalente no outro provider e, onde aceito, `mini`.
- **Tentativas por destino:** no máximo **2**. São 2 quando a primeira falha é `500`, com espera entre elas. É 1 em `429` e em travamento, que seguem direto para o próximo destino.
- **Só o gateway repete.** O cliente da aplicação usa `max_retries=0`, para que as tentativas não se multipliquem.

| Mecanismo | Onde mora |
|---|---|
| Prazo por destino, retry com backoff e cadeia de fallback | Gateway, `gateway/config.yaml` |
| Prazo total e prazos do stream | Aplicação: constantes de cada feature, aplicadas em `app/helpdesk/gateway.py` e `jobs.py` |
| Conversão da falha final em `503`, `failed` ou evento `error` | Aplicação: `gateway.py`, `main.py`, `jobs.py` e `suggestion.py` |

O prazo total fica na aplicação porque o gateway define as repetições pelo primeiro erro: um `500` seguido de travamento gasta a repetição esperando. Os prazos por destino, sozinhos, passariam de 15 s na F1.

| Feature | Prazo por destino | Prazo na aplicação |
|---|---|---|
| F1 | 4 s | 14 s no total |
| F2 | 4 s sem receber nada | 20 s até o primeiro texto; depois, 8 s de silêncio |
| F3 | 13 s nos `large`, 5 s no `mini` | 45 s por lote, 55 s para a tarefa |
| F4 | 4 s | 14 s no total |

### Dois `large` fora não é o mesmo que dois providers fora

Com os dois modelos `large` fora, os `mini` continuam no ar. Com os dois providers inteiros fora, não resta destino nenhum, e a política de modelo fraco não tem como ajudar. Medido pela borda, em `error_500`:

| Feature | Dois `large` fora | Dois providers inteiros fora |
|---|---|---|
| F1 | `200` pelo `mini`, em 4,92 s | `503` em 7,93 s |
| F2 | `200` pelo `mini`, primeiro texto em 5,13 s | `503` em 6,54 s |
| F3 | relatório completo pelo `mini`, em 9,07 s | `failed`, com motivo, em 6,72 s |
| F4 | **`503` em 5,13 s** | `503` em 4,40 s |

O corpo do `503` é `{"detail": "Serviço de IA indisponível no momento. Tente novamente."}`. O motivo do `failed` é o mesmo texto.

### F1 Classificar ticket: aceita o modelo fraco

- **Evidência:** nenhuma diferença em 5.000 tickets.
- **Motivo:** o cliente está esperando, e o `mini` deu a mesma resposta. Falhar não protegeria ninguém.

### F2 Sugerir resposta: aceita o modelo fraco

- **Evidência:** os 100 textos foram diferentes, com 1.067 caracteres em média contra 2.433. A abertura foi a mesma nos 100, e nenhuma orientação do `large` faltou. O que diminui é a repetição.
- **Motivo:** o atendente lê e edita antes de enviar. Um texto mais curto é melhor que começar do zero.
- **Limite:** o fallback só existe até o primeiro texto. Depois dele, emendar outro modelo misturaria duas respostas. Com o primário em `midstream_error`, o cliente recebeu o texto parcial e um evento `error` aos 5,09 s, com uma única chamada em `/admin/calls`.

### F3 Relatório de temas: aceita o modelo fraco

- **Evidência:** nenhuma diferença nos 34 lotes. O relatório do mês produzido só pelo `mini` foi idêntico ao do modo normal.
- **Motivo:** quem pediu recebe o mesmo relatório.
- **Limite:** o fallback é por lote, então um relatório pode combinar lotes de modelos diferentes. Se um lote esgota os destinos, o relatório inteiro falha.

### F4 Extrair dados do pedido: não aceita o modelo fraco

- **Evidência:** o `mini` errou o número em 717 dos 2.995 tickets que citam pedido (23,9%), porque pega o número da nota fiscal. No TK-00002, devolveu `#530720` (a nota) em vez de `#605065` (o pedido). Também perdeu o produto nos 953 tickets em que o `large` o encontrou.
- **Motivo:** o número errado tem formato válido e passa pela validação da aplicação. Sem revisão humana, viraria uma troca errada, que custa frete, estoque e cliente. Um `503` pode ser tentado de novo.
- **Onde está:** `extract-order-alt` não tem próximo destino em `fallbacks`, e não existe `extract-order-mini`.

## Consequências

- A queda de um provider deixa a resposta mais lenta, sem mudar o conteúdo. Com o primário em `error_500`, F1 e F4 responderam em cerca de 3,7 s, a F2 mostrou texto em 3,14 s e o relatório do mês ficou pronto em 14,22 s.
- A resposta não informa que veio do `mini`. Isso só aparece em `/admin/calls`.
- Quando um provider trava, cada pedido espera o prazo do primário antes de mudar de destino: cerca de 5 s na F1.
- Sem streaming, o gateway pode continuar tentando destinos depois que a aplicação desistiu. O custo dessa sobra é limitado pelos prazos por destino.
- Se o `mini` ou os prompts mudarem, a comparação precisa ser refeita, porque é ela que sustenta a decisão.

## Evidência

Para tirar do ar só os dois `large` e pedir uma extração:

```sh
curl -s -X POST localhost:8090/admin/reset
falhar() { curl -s -o /dev/null -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d "{\"provider\": \"$1\", \"model\": \"$2\", \"mode\": \"error_500\"}"; }
falhar openai gpt-fake-large
falhar anthropic claude-fake-large
curl -s -w '\nHTTP %{http_code}\n' -X POST localhost:8000/tickets/extraction \
  -H "Content-Type: application/json" -d '{"ticket_id": "TK-1", "text": "Meu pedido #481516 não chegou"}'
curl -s "localhost:8090/admin/calls"
```

O pedido devolve `503`, com duas chamadas em cada `large` e nenhuma ao `mini`. Trocando a rota por `/tickets/classification`, vem `200`: são cinco chamadas nesse pedido, a última ao `gpt-fake-mini`. Sem o campo `model`, o modo vale para o provider inteiro. `POST /admin/reset` desfaz a falha.

Tentativas medidas em `/admin/calls`, na ordem primário / equivalente / `mini`. Na F3, multiplique pelos 34 lotes do mês:

| Cenário | F1 | F2 | F3 (por lote) | F4 |
|---|---|---|---|---|
| Primário em `error_500` | 2/1/0 | 2/1/0 | 2/1/0 | 2/1 |
| Primário em `timeout` | 1/1/0 | 1/1/0 | 1/1/0 | 1/1 |
| Dois `large` em `error_500` | 2/2/1 | 2/2/1 | 2/2/1 | 2/2 |
| Dois providers em `error_500` | 2/2/2 | 2/2/2 | 2/2/2 | 2/2 |
| Dois providers em `timeout` | 1/1/1 | 1/1/1 | 1/1/1 | 1/1 |

Com os dois providers em `timeout`, F1, F2 e F4 responderam `503` em 12,19 s, 12,27 s e 8,16 s, e a F3 chegou a `failed` em 31,83 s.
