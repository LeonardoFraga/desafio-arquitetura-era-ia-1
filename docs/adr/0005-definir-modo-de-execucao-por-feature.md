# 0005. Definir o modo de execução de cada feature

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

Na aplicação recebida, as quatro features são síncronas. A sugestão deixa o atendente 16 s sem ver nada, e o relatório do mês termina em `504`, porque a borda encerra a requisição após 30 s sem receber nenhum byte.

Três perguntas orientam a escolha:

1. Alguém está esperando agora?
2. A resposta completa cabe no orçamento de latência?
3. O resultado é consumível aos poucos?

## Opções consideradas

1. **Síncrono.** É o mais simples, mas prende a conexão até o fim e só serve para respostas curtas.
2. **Streaming (SSE).** Reduz a espera percebida, mas a conexão continua aberta e um erro pode chegar depois do status `200`.
3. **Assíncrono (Asynchronous Request-Reply).** Libera a conexão, mas exige guardar estado e obriga o cliente a consultar o andamento.

## Decisão

| Feature | Modo | Medido pela borda, em modo normal |
|---|---|---|
| F1 Classificar | Síncrono | completa em 1,13 s |
| F2 Sugerir | Streaming | primeiro texto em 0,87 a 0,89 s; completa em cerca de 18,4 s |
| F3 Relatório | Assíncrono | aceite em 0,003 s; relatório pronto em 10,35 s |
| F4 Extrair | Síncrono | completa em 1,09 s |

### F1 Classificar ticket: síncrono

- **Contrato:** roda na abertura do ticket, com o cliente esperando a confirmação na tela. A saída é curta, de valores fixos.
- **Pergunta que decide:** "cabe no orçamento de latência?" Sim: 1,13 s para um limite de 3 s. Categoria e prioridade só servem completas, então streaming não ajudaria.
- **Falha:** um prazo total de 14 s garante resposta antes dos 15 s aceitos. No pior caso medido, com cada destino respondendo `500` e travando na repetição, veio `503` em 14,02 s.

### F2 Sugerir resposta: streaming

- **Contrato:** o atendente está olhando a tela e começa a ler e editar assim que o texto aparece. A saída é longa.
- **Pergunta que decide:** "é consumível aos poucos?" Sim. Alguém espera, e a resposta completa não cabe numa espera sem retorno. O texto parcial já é útil.
- **Falha:** a aplicação só envia o `200` depois de receber o primeiro texto. Antes disso, a falha ainda vira `503`. Depois, chega como evento `error` no stream. São até 20 s para o primeiro texto e, depois dele, até 8 s de silêncio, ambos abaixo dos 30 s da borda.

### F3 Relatório de temas: assíncrono

- **Contrato:** lê os 5.000 tickets do mês, em 34 lotes. Quem pede é um painel no navegador, que não expõe callback, e ninguém fica olhando.
- **Pergunta que decide:** "alguém está esperando agora?" Não. Por isso não há motivo para prender uma conexão. Sem callback, o painel consulta uma URL de status.
- **Por que não síncrono com lotes em paralelo:** em modo normal, os 10 s caberiam na borda. Com os dois `large` travados, o relatório ficou pronto em 30,02 s, acima do limite de 30 s sem bytes. O aceite também precisa sair em até 1 s.
- **Fluxo:** `202` com `Location` e `Retry-After: 5`. O status responde `200` com `pending`, `running` ou `failed`, e `303` para o resultado quando termina.
- **Falha:** os lotes partem juntos. Se um falha em definitivo, os outros são cancelados e a tarefa vai a `failed`, porque um relatório parcial não cobriria o período pedido. O prazo é de 45 s por lote e de 55 s para a tarefa, abaixo dos 60 s aceitos.

### F4 Extrair dados do pedido: síncrono

- **Contrato:** alimenta uma automação de troca e devolução, sem revisão humana. Um campo errado gera uma troca errada.
- **Pergunta que decide:** "cabe no orçamento de latência?" Sim: 1,09 s para um limite de 15 s. A automação precisa dos campos completos para agir, então não há o que consumir aos poucos.
- **Falha:** o mesmo prazo de 14 s da F1. A automação recebe os dados ou um `503` explícito.

## Consequências

- F2 e F3 mudaram de contrato em relação à `v2-decoupled`. Quem as consome precisa ler SSE e seguir o fluxo `202`, status, `303`.
- Na F2, o status `200` não garante sucesso. O cliente precisa tratar o evento `error`.
- A F2 limita o silêncio, não a duração total. Com os dois providers lentos, o texto terminou aos 30,14 s, sem `504`, porque os trechos continuaram chegando.
- **O custo do assíncrono:** o estado das tarefas fica na memória da aplicação (`app/helpdesk/jobs.py`).
  - O `app` precisa rodar com um único processo. Com dois, a consulta de status poderia cair no que não conhece a tarefa.
  - Um reinício perde as tarefas em andamento e os relatórios prontos. O id antigo passa a responder `404`, e é preciso pedir de novo.
  - Os resultados não expiram e ocupam memória até o reinício.
- Em troca, não há fila, worker nem banco para a aplicação. O desafio não pede que tarefas sobrevivam a reinício.

## Evidência

```sh
# F1: resposta completa e tempo total; para a F4, troque a rota por /tickets/extraction
curl -s -w '\n%{http_code} %{time_total}\n' -X POST localhost:8000/tickets/classification \
  -H "Content-Type: application/json" -d '{"ticket_id": "TK-1", "text": "Meu pedido #481516 não chegou"}'

# F2: o texto aparece aos poucos
curl -N -X POST localhost:8000/tickets/reply-suggestion \
  -H "Content-Type: application/json" -d '{"ticket_id": "TK-1", "text": "Meu pedido #481516 não chegou"}'

# F3: 202 com Location; depois, consultar o endereço recebido até o 303
curl -i -X POST localhost:8000/reports/topics \
  -H "Content-Type: application/json" -d '{"start": "2026-08-01", "end": "2026-08-31"}'
```

- O relatório do mês trouxe `total_tickets` igual a 5000, com 34 chamadas `topics` em `/admin/calls`. O JSON foi idêntico ao obtido com os lotes processados em série.
- Com um relatório do mês e dez sugestões em andamento, 51 pedidos de F1 e 51 de F4 responderam `200`, em até 1,38 s.
- Depois dos cenários de falha, `docker compose logs edge | grep -c ' 504 '` deu zero.
- `app/Dockerfile` inicia o `uvicorn` sem a opção `--workers`, ou seja, com um processo.
