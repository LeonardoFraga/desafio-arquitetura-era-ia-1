# 0001. Limitar o gasto mensal com IA a US$ 100

- Status: aceita
- Data: 2026-12-23
- Nível: corporativa

## Contexto

Na aplicação recebida, nada limita o gasto com modelos. Um pedido do relatório do mês que terminou em `504` ainda gerou 30 chamadas depois do erro, e as 34 chamadas do relatório custaram US$ 0,85 sem que ninguém o recebesse.

Quanto a empresa aceita gastar por mês é uma decisão de negócio: vale para as quatro features e não depende de modelo ou ferramenta. A estimativa abaixo foi calculada com os tokens médios medidos por tarefa e os preços do provider simulado. Ela supõe que os 5.000 tickets do mês passem uma vez por F1, F2 e F4, com um relatório mensal, sempre no modelo primário.

| Feature | Tokens por chamada (entrada / saída) | Chamadas | Custo no mês |
|---|---|---|---|
| F1 Classificar | 46 / 12 | 5.000 | US$ 1,18 |
| F2 Sugerir | 45 / 608 | 5.000 | US$ 46,28 |
| F3 Relatório | 222.114 / 12.162 (soma dos 34 lotes) | 34 | US$ 0,85 |
| F4 Extrair | 45 / 11 | 5.000 | US$ 1,11 |
| **Total** | | | **cerca de US$ 50** |

## Opções consideradas

1. Não ter teto e acompanhar a conta depois.
2. Teto de US$ 60: controle mais apertado, com cerca de 20% de folga.
3. Teto de US$ 100: cerca do dobro do uso estimado.

## Decisão

O teto é de **US$ 100 por mês**. Ele comporta duas vezes o uso estimado, e quase todo o gasto (94%) vem da F2, que o atendente pode pedir mais de uma vez para o mesmo ticket. Com US$ 60, um mês de pico pararia o atendimento.

O teto é um só para as quatro features e está na chave que a aplicação usa no gateway ([ADR 0007](0007-governar-chaves-orcamentos-e-limites.md)).

## Consequências

- O gasto da aplicação tem um máximo conhecido, e a recusa acontece antes de a chamada chegar ao provider.
- Quando o teto estoura, **as quatro features param juntas**. F1, F2 e F4 respondem `503`. A F3 ainda aceita o pedido com `202`, e a tarefa termina em `failed` com a mesma mensagem.
- O `503` não diz ao cliente que o motivo foi o orçamento. Quem opera precisa consultar o gasto da chave no gateway.
- O teto pode ser ultrapassado pelo custo das chamadas já aceitas quando ele é atingido, porque a recusa olha o gasto registrado.

## Evidência

O valor está em `gateway/create_keys.py` (`max_budget=100, budget_duration="1mo"`). O gasto acumulado e a próxima virada aparecem na consulta à chave:

```sh
. ./.env
docker compose exec -T edge curl -s -H "Authorization: Bearer $GATEWAY_MASTER_KEY" \
  "http://gateway:4000/key/info?key=$GATEWAY_APP_KEY"
```

Medido: depois de F1, F4 e um relatório de um dia, o gasto gravado (US$ 0,024111) foi igual ao calculado pelos tokens de `/admin/calls`.

Os US$ 100 não foram esgotados em teste. A recusa foi medida numa instância separada, com o teto da chave da aplicação reduzido a US$ 0,0001. O gateway respondeu `429` com `type: budget_exceeded`. Pela borda, F1, F2 e F4 responderam `503` em até 0,02 s. A F3 respondeu `202`, e a tarefa chegou a `failed`, com motivo, em 0,2 s. Nenhuma chamada nova apareceu em `/admin/calls`. A conversão do `429` em `503` está em `translated_errors`, em `app/helpdesk/gateway.py`.
