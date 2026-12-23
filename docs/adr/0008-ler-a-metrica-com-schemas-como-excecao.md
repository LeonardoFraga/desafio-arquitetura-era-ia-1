# 0008. Ler a métrica de acoplamento com `schemas` como única exceção

- Status: aceita
- Data: 2026-12-23
- Nível: software

## Contexto

A métrica aponta como zona de dor o componente com A < 0,5, I < 0,5 e D ≥ 0,5: concreto e com muitos dependentes. Na `v1-coupled`, três estão nela: `config` (D 1,00), `schemas` (D 1,00) e `llm` (D 0,80).

A fórmula não distingue o concreto que muda do concreto que quase nunca muda. É preciso dizer como ler o número e o que fica como exceção.

| Componente | `v1-coupled`: Ca/Ce, I, A, D | `main`: Ca/Ce, I, A, D |
|---|---|---|
| `config` | 6/0, 0,00, 0,00, **1,00** | não existe |
| `llm` | 4/1, 0,20, 0,00, **0,80** | não existe |
| `schemas` | 5/0, 0,00, 0,00, **1,00** | 8/0, 0,00, 0,00, **1,00** |
| `ports` | não existe | 8/1, 0,11, 0,67, 0,22 |
| `gateway` | não existe | 1/1, 0,50, 0,00, 0,50 |
| `jobs` | não existe | 1/2, 0,67, 0,00, 0,33 |
| `classification`, `extraction`, `suggestion` | 1/3, 0,75, 0,00, 0,25 | 1/2, 0,67, 0,00, 0,33 |
| `report` | 1/4, 0,80, 0,00, 0,20 | 1/2, 0,67, 0,00, 0,33 |
| `tickets` | 1/1, 0,50, 0,00, 0,50 | 1/2, 0,67, 0,00, 0,33 |
| `main` | 0/5, 1,00, 0,00, 0,00 | 0/9, 1,00, 0,00, 0,00 |

## Opções consideradas

1. Exigir que nenhum componente fique na zona. Obrigaria a criar abstrações para tipos de dados só para mudar o número.
2. Declarar `schemas` e `gateway` como exceções. O desafio não permite isentar o componente que chama o gateway, e ele é justamente o que mais pode mudar.
3. Declarar só `schemas`.

## Decisão

**`schemas` é a única exceção, estável por natureza.** Ele contém tipos de valor do contrato HTTP e do domínio, sem comportamento nem dependência de outro componente. Só muda quando o contrato muda: na `main`, por exemplo, ganhou o estado da tarefa quando a F3 virou assíncrona. Ter muitos dependentes é o esperado de um vocabulário comum.

**Só `main` pode importar `gateway`.** Com I = 0,50, ele está na fronteira da zona, que exige I < 0,5. Um segundo dependente o colocaria dentro dela, e com razão: outro módulo passaria a conhecer o cliente concreto.

## Consequências

A estrutura ficou melhor por motivos que não dependem do número:

- **Quem muda ficou isolado.** Na v1, as quatro features importavam `llm`, com os SDKs, e `config`, com modelos e credenciais. Agora importam só `ports` e `schemas`. O SDK está em `gateway`, que nenhuma feature conhece.
- **`config` foi dissolvido, não escondido.** Ele misturava decisões de donos diferentes. Modelos e credenciais dos providers foram para o serviço `gateway`, a leitura do ambiente para `main`, e o tamanho do lote para `report`.
- **O ponto mais usado é um contrato.** `ports` tem oito dependentes e define o que a aplicação precisa, não como é feito. O A é 0,67, e não 1,00, porque ele também contém a exceção `ModelUnavailable`, que faz parte do contrato.
- **`jobs` não conhece o relatório.** Recebe uma função e cuida de estado e prazo.

**O D das features subiu**, de 0,25 (0,20 em `report`) para 0,33. Elas perderam dependências, o que reduz I, e continuam concretas. O número piorou porque dependem de menos coisas. O ganho está em de quem dependem, e isso o D não mostra. Nenhum import foi acrescentado para compensar.

A regra sobre `gateway` precisa ser conferida em cada mudança, porque basta um import para quebrá-la.

## Evidência

```sh
python3 metrics/coupling.py app/helpdesk main
grep -rnE "from \.gateway|import gateway" app/helpdesk
```

O primeiro comando gera `metrics/results/main.csv` e o gráfico, com `schemas` como único componente na zona de dor. O segundo encontra só a linha de `main.py`.

A medição da v1 se repete com o mesmo script sobre um checkout da tag: `git worktree add ../v1 v1-coupled` e `python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled`.
