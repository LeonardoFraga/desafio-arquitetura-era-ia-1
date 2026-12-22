# Plano de refatoração: da `v1-coupled` à `v2-decoupled`

O objetivo é que a aplicação peça uma capacidade ("classificar ticket") e a infraestrutura decida modelo, provider, formato e credencial. O comportamento externo não muda nesta etapa: mesmas rotas, mesmos modos de resposta, mesma saída. Streaming, execução assíncrona, fallback e orçamentos vêm depois da tag.

Este é o plano original, escrito antes do piloto. Todo valor marcado como **projeção** foi calculado sobre a estrutura planejada, não sobre código da aplicação.

## 1. Ponto de partida

Medição da `v1-coupled` (`metrics/results/v1-coupled.csv`). Zona de dor: A < 0,5, I < 0,5 e D ≥ 0,5.

| Componente | Ca | Ce | I | A | D | Zona de dor |
|---|---|---|---|---|---|---|
| `config` | 6 | 0 | 0,00 | 0,00 | 1,00 | sim |
| `schemas` | 5 | 0 | 0,00 | 0,00 | 1,00 | sim |
| `llm` | 4 | 1 | 0,20 | 0,00 | 0,80 | sim |
| `tickets` | 1 | 1 | 0,50 | 0,00 | 0,50 | não, na fronteira |
| `classification`, `extraction`, `suggestion` | 1 | 3 | 0,75 | 0,00 | 0,25 | não |
| `report` | 1 | 4 | 0,80 | 0,00 | 0,20 | não |
| `main` | 0 | 5 | 1,00 | 0,00 | 0,00 | não |

**O alvo é `llm` e `config`, não as features.** Os dois são concretos, têm muitos dependentes e guardam o que mais muda: provider, modelo, formato da API e credencial. As features têm D baixo, mas dependem diretamente deles. É por isso que trocar um modelo exige reconstruir a aplicação.

`schemas` tem o mesmo D de `config` por outro motivo: são tipos de valor do contrato HTTP, sem comportamento, que só mudam se o contrato mudar. Será declarado estável por natureza no ADR da métrica. É a única exceção prevista.

## 2. Componentes-alvo

| Componente | Estratégia | O que muda | Motivo arquitetural |
|---|---|---|---|
| `ports` (novo) | Aumentar A | Define `LanguageModel` (gera texto para uma capacidade lógica) e `TicketSource` (tickets de um período) | O ponto de que todos dependem passa a ser um contrato, não um SDK |
| `llm` → `gateway` | Inverter a dependência | `llm` sai. `gateway` implementa `LanguageModel` e é o único módulo com SDK, num só formato de API | Trocar SDK ou gateway afeta um arquivo que nenhuma feature importa |
| `config` | Reduzir Ca até eliminar | O módulo é dissolvido (tabela abaixo) | Ele junta decisões de donos diferentes, e por isso seis módulos dependem dele |
| `classification`, `extraction`, `suggestion`, `report` | Inverter e compor | Recebem a porta pronta como argumento. Guardam a regra, a mensagem ao modelo e o nome da capacidade | A regra deixa de saber quem responde. Sem classe-base de feature: o que elas compartilham é um colaborador, não comportamento a herdar |
| `tickets` | Inverter a dependência | Implementa `TicketSource`, recebe o caminho do arquivo e devolve um tipo `Ticket` em vez de `dict` | `report` deixa de conhecer o arquivo e os campos do JSON |
| `main` | Compor | Lê o ambiente, cria os adaptadores e os entrega às features | Um único lugar sabe quais peças concretas estão em uso |
| `schemas` | Nenhuma | Ganha só o tipo `Ticket` | Estável por natureza |

Destino do conteúdo de `config`:

| Hoje em `config` | Passa para |
|---|---|
| Chaves, endereços dos providers e nomes de modelos | `gateway/`, fora da aplicação |
| Endereço e chave do gateway, caminho do arquivo de tickets | `main` |
| Tickets por lote | `report` |
| `MAX_OUTPUT_TOKENS` | Configuração do gateway: só existe porque o formato Messages o exige |

### Estrutura-alvo da `v2-decoupled` (projeção)

| Componente | Importa | Ca | Ce | I | A | D |
|---|---|---|---|---|---|---|
| `ports` | `schemas` | 6 | 1 | 0,14 | 1,00 | 0,14 |
| `gateway` | `ports` | 1 | 1 | 0,50 | 0,00 | 0,50 |
| `tickets` | `ports`, `schemas` | 1 | 2 | 0,67 | 0,00 | 0,33 |
| cada uma das 4 features | `ports`, `schemas` | 1 | 2 | 0,67 | 0,00 | 0,33 |
| `schemas` | nada | 7 | 0 | 0,00 | 0,00 | 1,00 |
| `main` | as 4 features, `gateway`, `tickets`, `schemas` | 0 | 7 | 1,00 | 0,00 | 0,00 |

Duas leituras que o número sozinho não dá:

- **O D das features sobe** (0,25 ou 0,20 para 0,33), porque elas passam a ter menos dependências. É aceitável: o ganho está em de quem dependem, não na distância.
- **`gateway` fica na fronteira da zona** (I = 0,50). Se um segundo módulo o importar, entra na zona de dor, e ele não pode ser exceção. Só `main` o importa.

## 3. O gateway nesta etapa

LiteLLM Proxy v1.102.1 no serviço `gateway`, com configuração em `gateway/`, e um Postgres, exigido pelas chaves virtuais (terá ADR próprio). A divisão atual de providers é mantida:

| Capacidade lógica | Feature | Modelo físico na v2 |
|---|---|---|
| `classify-ticket` | F1 | `gpt-fake-large` |
| `suggest-reply` | F2 | `claude-fake-large` |
| `topics-report` | F3 | `claude-fake-large` |
| `extract-order` | F4 | `gpt-fake-large` |

Mínimo exigido na tag:

- a aplicação chama modelos só pelo gateway, com nomes lógicos e uma chave virtual, nunca a chave mestra;
- as chaves dos providers chegam ao `gateway` e ao `provider-fake`, e não ao `app`: o `env_file` do `app` dá lugar a variáveis explícitas;
- a chave virtual é criada na subida, sem passo manual, e o gateway só fica saudável depois disso;
- toda capacidade tem um modelo `large` por trás;
- `edge` e `provider-fake` continuam numa rede comum do compose, porque a suíte consulta o provider pela rede da borda.

**Tempo.** A F2 segue síncrona, com cerca de 16 s, e a F3 com dois lotes leva cerca de 20 s. A borda corta aos 30 s. O timeout do cliente fica em 25 s por chamada; prazos curtos nesta etapa quebrariam a F2. O relatório do mês (34 lotes em série) continua terminando em `504`: a correção é mudança de contrato e fica para depois da tag.

**Repetição.** Um só lugar repete. O cliente da aplicação usa zero retries e o gateway usa dois, declarados na configuração. São as mesmas três tentativas da v1.

**Fica para depois da tag:** fallback, timeouts por capacidade, orçamento, limite de requisições e erros `503`. Até lá, uma falha do provider continua chegando como `500`.

## 4. Critério de pronto

A `v2-decoupled` está pronta quando tudo abaixo for verdade no mesmo commit, com as imagens reconstruídas:

| Critério | Como se observa |
|---|---|
| Métrica | Nenhum componente na zona de dor além de `schemas`; `llm` e `config` não existem; só `main` importa `gateway`; o script não emite avisos |
| Comportamento | `./tests/characterization/run.sh` passa inteira |
| Suíte intocada | `git diff v1-coupled -- tests/characterization/` vazio |
| Uso exclusivo do gateway | Com tudo no ar, cada feature gera chamadas em `/admin/calls`. Com o serviço `gateway` parado, as quatro falham e o registro não cresce |
| Sem modelos físicos | `grep -rE "gpt-fake\|claude-fake" app/` vazio |
| Sem chaves no código | `grep -rE "FAKE_OPENAI_KEY\|FAKE_ANTHROPIC_KEY\|sk-fake-openai\|sk-ant-fake" app/` vazio |
| Sem chaves no ambiente | `docker compose exec app env` e a definição de `app` em `docker compose config` não trazem as chaves dos providers |
| Áreas proibidas | `git diff v1-coupled -- provider-fake/ edge/ data/` vazio |

Os valores projetados de D não são meta. Diferença entre projeção e medição precisa de explicação, não de ajuste no código para bater o número.

## 5. Piloto: `classification`

### Por que este componente

- Tem a mesma forma das outras features (regra, `llm` e `config`), então o que valer para ele vale para elas.
- Não depende de `tickets`: isola a inversão do modelo.
- Responde em cerca de 1,1 s com valores fixos, e tem 15 casos na suíte. O ciclo de verificação é curto e qualquer diferença aparece.
- `extraction` serviria igualmente, mas um erro nela vira troca errada, sem revisão humana. `suggestion` é lenta, e `report` mistura duas inversões.

O limite da escolha: a F1 só usa a OpenAI. Ela não exercita o formato Messages, a saída longa nem os lotes. Por isso o piloto inclui verificações feitas direto no gateway, com configuração temporária, sem mexer nas outras features.

### Escopo

Entram `ports` só com `LanguageModel`, `gateway`, `classification`, a montagem em `main` e os serviços novos no compose. As outras três features continuam em `llm` e `config`. Durante o piloto, portanto, o `app` ainda recebe as chaves dos providers; os critérios de ausência valem só na tag.

### O que o piloto precisa provar na aplicação

| Componente | Antes (medido): Ca/Ce, D | Depois (projeção): Ca/Ce, D |
|---|---|---|
| `classification` | 1/3, 0,25 | 1/2, 0,33 |
| `llm` | 4/1, 0,80 | 3/1, 0,75 |
| `config` | 6/0, 1,00 | 5/0, 1,00 |
| `ports` | não existe | 2/0, 0,00 |
| `gateway` | não existe | 1/1, 0,50 |
| `main` | 0/5, 0,00 | 0/6, 0,00 |

Também precisa provar: suíte completa passando e intocada; `classification` sem importar `llm`, `config` nem `gateway`; e a chamada da F1 visível em `/admin/calls`, vinda do gateway.

### Perguntas sobre o gateway

As expectativas vêm de documentação e leitura de código da v1.102.1. Nada disso foi executado ainda.

| # | Pergunta | Expectativa | Como verificar | Bloqueia a v2 |
|---|---|---|---|---|
| 1 | A saída das quatro tarefas é idêntica nos dois `large`, com o limite de tokens vindo do gateway? | Sim | Comparar com a resposta direta do provider | sim |
| 2 | Quantas tentativas um `error_500` gera? | Só as configuradas no gateway | Contar em `/admin/calls` | sim |
| 3 | Quanto tempo o gateway acrescenta? | Até 0,3 s na mediana (meta deste plano) | 20 chamadas da F1, pelo gateway e direto | sim |
| 4 | A subida do zero cria a chave virtual sem passo manual, e repetir a subida não quebra? | Sim | Subir com volume vazio e de novo; anotar tempo e memória | sim |
| 5 | Trocar o modelo de uma capacidade exige só configuração e reinício do `gateway`? | Sim | Trocar, reiniciar, conferir `/admin/calls` e que o `app` não reiniciou | sim |
| 6 | Orçamento e limite recusam antes do provider, inclusive após reinício? | Sim, ambos com `429`; gasto muito recente pode se perder no reinício | Chaves de teste com valores mínimos; `/admin/calls` não cresce | não |
| 7 | O fallback atende quando o primário devolve erro ou trava antes de responder? | Sim | `error_500` e `timeout` no primário | não |
| 8 | E com streaming em `slow`, em que o `200` chega antes do primeiro texto? | Provável erro, sem fallback | `slow` no primário, com streaming | não |
| 9 | O streaming passa sem acúmulo, e o `midstream_error` chega como erro nos dois formatos? | Sim | Tempo do primeiro trecho; um caso por provider | não |
| 10 | O gateway aguenta as 34 chamadas simultâneas do relatório do mês? | Sim, em cerca de 10 s | 34 lotes reais em paralelo | não |

As perguntas 6 a 10 não impedem a tag, mas podem mudar o desenho da etapa seguinte. É mais barato saber antes de migrar as outras features.

### Hipóteses a testar

1. **A métrica quase não vai mostrar ganho no piloto.** Na projeção, `config` fica em D 1,00, `llm` cai só para 0,75 e `classification` piora. Se confirmar, reduzir o Ca de `config` aos poucos não serve como sinal de progresso, e o D só poderá julgar o conjunto, depois que o último consumidor sair.
2. **Uma única operação na porta atende às quatro features na v2.** Se a F2 ou a F3 pedirem algo além de capacidade e mensagem, a porta muda antes da escala.
3. **O gateway esconde a diferença entre os dois formatos de API.** Se vazar algum detalhe, ele fica contido em `gateway`, nunca nas features.

### Decisão ao final

| Resultado | Condição |
|---|---|
| **Seguir** | Suíte passa, dependências como planejado e perguntas 1 a 5 com a resposta esperada |
| **Ajustar** | Suíte passa, mas a medição contradiz a projeção, a porta não serve às outras features, ou alguma das perguntas 6 a 10 falha. Revisar o plano antes de escalar |
| **Abandonar** | A saída muda pelo gateway, a repetição não é controlável ou a subida exige passo manual, sem solução por configuração. Reverter o piloto e reabrir a escolha do gateway; o desenho com portas continua válido |

## 6. Escala

Um componente por vez, um commit por passo. A ordem vai do mais parecido com o piloto ao mais diferente.

| Passo | Migra | Novidade em relação ao anterior | Verificação específica | Projeção: Ca de `config`; Ca e D de `llm` |
|---|---|---|---|---|
| 1 | `extraction` (F4) | Nenhuma: repete o padrão | F4 pelo gateway; `llm` perde a função da OpenAI | 4; 2 e 0,67 |
| 2 | `suggestion` (F2) | Formato Messages por trás do gateway, saída longa | Texto idêntico; resposta em cerca de 16 s, sem `504` | 3; 1 e 0,50 |
| 3 | `tickets` e `report` (F3) | Segunda porta, vários lotes | Dois lotes em cerca de 20 s, sem `504`; uma chamada por lote | removidos |
| 4 | Limpeza | Sai a dependência `anthropic`; o `app` perde as chaves dos providers | Critério de pronto completo | não se aplica |

`llm` e `config` são apagados no passo 3, quando perdem o último consumidor. Em todo passo rodam a suíte completa e a métrica, e se confere que nenhuma feature já migrada voltou a importar `llm`, `config` ou `gateway`.

Depois do passo 4, o commit recebe a tag `v2-decoupled`. A medição é feita sobre um checkout da tag e versionada em `metrics/results/`.

## 7. Handoff para o agente de IA

O agente escreve o código. Ele não decide se o código está aceito.

**O que ele recebe, a cada passo:** este plano, o passo a executar (um só), o código de `app/`, os resultados do passo anterior e os comandos de verificação.

**Regras:**

- Alterar apenas o que o passo pede. Não tocar em `tests/characterization/`, `metrics/`, `provider-fake/`, `edge/` nem `data/`.
- Evoluir o código existente, sem reescrever. As regras de cada feature, as mensagens de erro e as rotas ficam como estão.
- Manter as rotas como funções síncronas (`def`), que o FastAPI executa em threads: a suíte verifica que uma sugestão em andamento não segura uma classificação.
- Importar sempre do módulo que define o nome, nunca por reexport de `__init__.py`, que a régua não conta.
- Nenhum import, classe abstrata ou módulo que exista só para mudar a métrica.
- Nenhum nome de modelo, provider ou chave em `app/`, inclusive em comentários.
- Se o plano não servir, parar e dizer por quê, em vez de improvisar.

**Aceite.** O agente pode rodar as verificações enquanto trabalha, mas o relato dele não conta como prova. Quem conduz a refatoração executa tudo de novo, nesta ordem, e para na primeira falha:

1. **Escopo:** `git diff --stat` mostra só arquivos do passo.
2. **Testes:** `docker compose up -d --build --wait`, `curl -s -X POST localhost:8090/admin/reset` e `./tests/characterization/run.sh`. A reconstrução é obrigatória, porque a suíte testa o container no ar.
3. **Métrica:** `python3 metrics/coupling.py app/helpdesk <passo> --output <pasta temporária>`. Rejeita se houver aviso, componente novo na zona de dor ou dependência fora da tabela de estrutura.
4. **Caminho da chamada:** `/admin/calls` mostra o modelo e o número de chamadas esperados.
5. **Leitura do diff:** cada import é usado, cada porta tem quem a implemente e quem a consuma, e a regra da feature não mudou.

Teste e métrica podem rejeitar sozinhos; aceitar exige os cinco itens. Um teste que falha nunca é corrigido na suíte.

**Rejeição.** A entrega volta com a saída exata do comando que falhou, sem a solução pronta. Duas rejeições seguidas pelo mesmo motivo param o passo: o problema provavelmente está no plano, que é revisto antes de nova tentativa.

**Registro.** Para cada entrega se anota o que foi pedido, o resultado das verificações, a decisão e o motivo.
