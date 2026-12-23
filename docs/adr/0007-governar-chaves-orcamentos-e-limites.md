# 0007. Governar chaves, orçamentos e limites no gateway

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

Na aplicação recebida, as chaves dos providers ficam no ambiente do `app`, sem limite de gasto ou de uso. O teto mensal do [ADR 0001](0001-limitar-gasto-mensal-com-ia.md) precisa de um mecanismo que recuse a chamada antes de ela custar algo.

Também é preciso demonstrar as duas recusas, por orçamento e por limite de requisições, sem parar o helpdesk e sem gastar US$ 100.

## Opções consideradas

1. Uma chave só, com orçamento e limite. Demonstrar a recusa bloquearia a aplicação.
2. Uma chave por feature, cada uma com seu orçamento. O teto é um só, e a aplicação teria quatro credenciais.
3. Uma chave para a aplicação e duas só para demonstração.

## Decisão

Opção 3. As chaves são criadas na subida por `gateway/create_keys.py`, sem passo manual:

| Chave | Quem usa | Capacidades | Orçamento | Limite de requisições |
|---|---|---|---|---|
| `app` | A aplicação | As quatro | US$ 100 por mês | Não tem |
| `demo-budget` | Quem executa o roteiro de governança | `classify-ticket` | US$ 0,0001 | Não tem |
| `demo-limit` | Quem executa o roteiro de governança | `classify-ticket` | Não tem | 2 por minuto |

**A chave da aplicação não tem limite de requisições** porque um relatório do mês dispara 34 chamadas de uma vez, e uma recusa em qualquer lote faz o relatório inteiro falhar. Um limite baixo quebraria a F3 em uso normal, e não há medição de uso que sustente um valor alto. O risco a conter é o custo, e o orçamento cuida dele.

As chaves dos providers e a chave mestra ficam no serviço `gateway`. A mestra é usada na criação das chaves e em consultas administrativas, nunca pela aplicação.

## Consequências

- O gateway recusa antes de chamar o provider: a chamada recusada não custa nada e não aparece em `/admin/calls`.
- O primeiro pedido com `demo-budget` passa e o segundo é recusado, porque a recusa compara o gasto já feito com o teto. A primeira chamada custa cerca de US$ 0,00015.
- As duas recusas usam `429`. A de orçamento traz `type: budget_exceeded`; a de limite, a mensagem `Rate limit exceeded`. A aplicação converte as duas em `503`.
- Reiniciar o gateway zera o contador por minuto e o gasto da `demo-budget`, o que torna o roteiro repetível. O gasto da chave `app` é preservado.
- O gateway só conhece o custo das chamadas que terminam nele. Uma chamada abandonada por prazo pode ser concluída e cobrada pelo provider sem entrar no orçamento.
- O gateway só fica saudável depois que as chaves existem. Se o script falha, a subida falha.

## Evidência

O roteiro de governança do README pede `classify-ticket` diretamente ao gateway com cada chave de demonstração e conta as chamadas no provider. Foi executado duas vezes, com um reinício do gateway entre elas e o mesmo resultado:

| Pedido | Resposta | Total em `/admin/calls` |
|---|---|---|
| `demo-budget`, 1º | `200` | 1 |
| `demo-budget`, 2º | `429`, `budget_exceeded` | **1** |
| `demo-limit`, 1º e 2º | `200` | 2 e 3 |
| `demo-limit`, 3º | `429`, `Rate limit exceeded` | **3** |

`docker compose exec app env` mostra só a chave da aplicação, sem a chave mestra e sem as dos providers.
