# 0004. Pedir capacidades lógicas e mapear os modelos no gateway

- Status: aceita
- Data: 2026-12-23
- Nível: solução

O nível é solução porque a decisão define o contrato entre dois serviços, `app` e `gateway`, e a divisão de responsabilidade entre eles. Nenhum dos dois pode mudar um nome sozinho.

## Contexto

Na `v1-coupled`, o nome do modelo é uma constante em `config.py`, copiada para a imagem. Reiniciar o container não troca o modelo; só uma imagem nova troca.

Os dois `large` são intercambiáveis: em 500 tickets de `classify`, 500 de `extract`, 100 de `suggest` e nos 34 lotes de `topics`, não houve nenhuma diferença de saída entre eles. O que muda é o preço, e quem para quando um provider cai.

## Opções consideradas

Para o nome que a aplicação usa:

1. O nome do modelo físico, enviado ao gateway.
2. Um nome por qualidade, como "large" e "mini". Features com o mesmo nome teriam de trocar de modelo juntas.
3. Um nome por capacidade, um para cada feature.

Para a escolha dos primários:

1. Todos na OpenAI: a mesma saída, por cerca de US$ 34 no mês em vez de US$ 49, com as premissas do [ADR 0001](0001-limitar-gasto-mensal-com-ia.md) (cálculo).
2. Divididos entre os dois providers, como na aplicação recebida.

## Decisão

A aplicação pede **uma capacidade por feature**, e os primários ficam **divididos entre os providers**:

| Capacidade | Feature | Primário | Equivalente (`-alt`) | Modelo fraco (`-mini`) |
|---|---|---|---|---|
| `classify-ticket` | F1 | `gpt-fake-large` | `claude-fake-large` | `gpt-fake-mini` |
| `suggest-reply` | F2 | `claude-fake-large` | `gpt-fake-large` | `claude-fake-mini` |
| `topics-report` | F3 | `claude-fake-large` | `gpt-fake-large` | `claude-fake-mini` |
| `extract-order` | F4 | `gpt-fake-large` | `claude-fake-large` | não tem |

Com a divisão, a queda de um provider atrasa duas features, e não as quatro. Isso custa cerca de US$ 15 por mês e cabe no teto.

## Consequências

- Trocar o modelo de uma capacidade é alterar uma linha em `gateway/config.yaml` e reiniciar só o `gateway`. O preço acompanha o modelo, porque está na mesma âncora YAML.
- **Levar o primário para o outro provider exige trocar também a linha `-alt`.** Sem isso, primário e equivalente ficam no mesmo provider, e a queda dele derruba os dois `large` da capacidade.
- A aplicação não consegue escolher o modelo fraco: a chave dela só aceita os quatro nomes principais, e pedir `classify-ticket-mini` diretamente devolve `403`. Só o fallback chega aos outros destinos.
- Criar uma capacidade exige mudar os dois lados e a lista de permissões em `gateway/create_keys.py`.

## Evidência

- `grep -rE "gpt-fake|claude-fake" app/` não retorna nada.
- Em modo normal, uma chamada de cada feature aparece em `/admin/calls` com o primário da tabela.
- Na troca medida, `classify-ticket` passou de `*gpt-fake-large` para `*claude-fake-large`. Depois de `docker compose restart gateway`, a chamada seguinte da F1 apareceu como `anthropic`, `claude-fake-large`, e o horário de início do container `app` não mudou.
