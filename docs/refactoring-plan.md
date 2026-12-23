# Plano de refatoração: da `v1-coupled` à `v2-decoupled`

O objetivo é que a aplicação peça uma capacidade ("classificar ticket") e a infraestrutura decida modelo, provider, formato e credencial. O comportamento externo não muda nesta etapa: mesmas rotas, mesmos modos de resposta, mesma saída. Streaming, execução assíncrona, fallback e orçamentos vêm depois da tag.

As seções 1 a 7 são o plano original, escrito antes do piloto e mantido como estava. Nelas, todo valor marcado como **projeção** foi calculado sobre a estrutura planejada, não sobre código da aplicação. A seção 8 traz o resultado do piloto, a 9 o que mudou no plano e a 10 o registro das entregas do agente. **Onde a seção 9 diverge das anteriores, vale a 9.**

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

## 8. Resultado do piloto

**Decisão: ajustar e seguir.** A suíte passou, as dependências ficaram como planejado e as perguntas 1 a 5 tiveram a resposta esperada. O ajuste vem da pergunta 8, que contradisse a expectativa, e de problemas de operação do gateway. Nada disso muda a porta nem a escolha do LiteLLM.

O piloto está no commit `2aaaf77`. As perguntas 2 a 5 foram respondidas no ambiente do repositório. As outras usaram um ambiente temporário separado, com o mesmo provider, gateway e banco e a configuração de resiliência prevista para depois da tag.

### Medição antes e depois

Os dois lados foram medidos com `metrics/coupling.py`, sem avisos. Todos os valores coincidem com a projeção da seção 5.

| Componente | Antes: Ca/Ce, D | Depois: Ca/Ce, D |
|---|---|---|
| `classification` | 1/3, 0,25 | 1/2, 0,33 |
| `llm` | 4/1, 0,80 | 3/1, 0,75 |
| `config` | 6/0, 1,00 | 5/0, 1,00 |
| `ports` | não existia | 2/0, 0,00 |
| `gateway` | não existia | 1/1, 0,50 |
| `main` | 0/5, 0,00 | 0/6, 0,00 |

Os demais componentes não mudaram. `llm` e `config` continuam na zona de dor.

### Respostas às perguntas

| # | Resposta | Observado |
|---|---|---|
| 1 | Sim | 43 entradas das quatro tarefas, nos dois `large`, direto e pelo gateway: mesmo texto. A maior saída teve 613 tokens, para um limite de 2.000 |
| 2 | Só as do gateway | 3 chamadas por requisição, em `error_500` e em `error_429` |
| 3 | 0,012 s na mediana | 1,083 s direto e 1,095 s pelo gateway, em 20 chamadas de cada |
| 4 | Sim | Do zero em 23 a 25 s, com as imagens já baixadas; com o volume existente e a mesma chave, em 19,8 s. O `gateway` ocupa 535 MiB após a subida |
| 5 | Sim | A F1 passou a ser atendida pelo outro `large` depois de reiniciar só o `gateway`; o `app` não reiniciou |
| 6 | Sim, com ressalvas | Recusa com `429` em cerca de 0,01 s, sem chamada ao provider. Reiniciar zera o limite por minuto. O gasto sobrevive ao reinício normal, mas o mais recente se perde se o processo for morto |
| 7 | Sim | Na F1, sucesso pelo equivalente em cerca de 3 s com `error_500` e em 5,2 s com `timeout` |
| 8 | **Há fallback, ao contrário do esperado** | Com o primário em `slow`, primeiro texto em 4,9 s pelo equivalente. Com os dois `large` em `slow`, a lista de fallbacks falha em 8,1 s sem tentar o `mini`; em cadeia, o `mini` responde em 8,4 s |
| 9 | Sim | Primeiro texto em cerca de 0,8 s, de um total de 18 s. O `midstream_error` chega como evento de erro nos dois providers |
| 10 | Sim | 34 lotes em 10,0 a 10,2 s, somando 5.000 tickets. Com os dois `large` em `timeout`, 29,6 a 29,7 s |

### Tempo e tentativas em falha

O número de tentativas é o da v1, mas a falha não se comporta igual:

| Falha do provider | v1 | F1 pelo gateway |
|---|---|---|
| `error_500` | 3 chamadas, `500` em 1,3 s (F4) | 3 chamadas, `500` em 4,5 a 5,3 s |
| `error_429` | não medido no piloto | 3 chamadas, erro em 6,8 a 7,0 s |
| `timeout` | `504` da borda aos 30 s | `500` aos 25 s, e o gateway continua trabalhando |

A demora extra é a espera entre tentativas, que o gateway também faz depois da última. No `timeout`, a segunda chamada ao provider começou cinco minutos depois da primeira, muito depois de a aplicação desistir. Com três tentativas de 300 s, seriam até 15 minutos de trabalho sem cliente (cálculo). A suíte não injeta falhas e por isso não acusa essas diferenças.

### Hipóteses

1. **A métrica quase não mostra ganho no piloto: confirmada.** `config` segue em 1,00, `llm` caiu só 0,05 e `classification` piorou.
2. **Uma única operação na porta atende às quatro features na v2: indício favorável, ainda sem prova.** As quatro capacidades responderam ao mesmo formato de chamada, mas F2, F3 e F4 ainda não usam a porta. O streaming, depois da tag, vai exigir uma segunda operação. **Confirmada em 22/12/2026, no passo 3:** as quatro features usam a mesma operação, só com capacidade e mensagem, e a suíte passa inteira.
3. **O gateway esconde a diferença entre os formatos: confirmada no sucesso e no streaming, parcial no erro.** O texto e o status do erro variam (`500`, `408` ou `429`). Essa diferença deve ficar contida em `gateway`.

### Achados da revisão independente

Nenhum bloqueou o piloto. Os três primeiros serão corrigidos antes do passo 1.

| Achado | Destino |
|---|---|
| Trocar a chave da aplicação no `.env`, com o volume antigo, impede a subida | Corrigir antes de escalar |
| Com volume existente, o healthcheck fica verde mesmo se o script de chaves falhar | Corrigir antes de escalar |
| `docker compose up` não reinicia o `gateway` quando só a configuração mudou | Corrigir antes de escalar |
| Sem prazo próprio, o gateway repete depois que a aplicação desistiu | Revisão 1 |
| Sem o banco, a F1 responde `200` logo após a parada e `500` depois de 75 s, quando o cache da chave expira | Limite conhecido: o Postgres vira dependência da chamada, não só da subida. Vai para o ADR do gateway |

## 9. Revisão do plano após o piloto

| # | O que era | O que passa a ser | O que motivou |
|---|---|---|---|
| 1 | Sem prazo no gateway até depois da tag; duas repetições para qualquer falha (seção 3) | Prazo de 20 s por tentativa já na v2, sem repetir `timeout`. `500` e `429` mantêm três tentativas | Segunda chamada cinco minutos depois da primeira, já sem cliente |
| 2 | "São as mesmas três tentativas da v1", como se a falha fosse equivalente (seção 3) | Mesma contagem, com tempo e status diferentes. Diferença aceita na v2 | `500` em cerca de 5 s, e não em 1,3 s; provider travado vira `500`, e não `504` |
| 3 | D medido a cada passo, sem dizer o que ele pode julgar (seções 6 e 7) | A cada passo valem as dependências; o D só julga o conjunto a partir do passo 3 | `config` perdeu um dependente e ficou em 1,00; `classification` melhorou no desenho e piorou no número |
| 4 | Expectativa de erro, sem fallback, em `slow` com streaming (pergunta 8); forma do fallback em aberto | Fallback em cadeia: o primário aponta para o equivalente, e este para o `mini`, onde o modelo fraco for aceito. Entra depois da tag | Dois `large` em `slow`: a lista falha em 8,1 s, a cadeia responde em 8,4 s |
| 5 | Erros `503` depois da tag, sem dizer o que converter (seção 3) | Depois da tag, o módulo `gateway` converte `500`, `408` e `429` em um único erro, que a borda recebe como `503` | O status final segue a última falha, e os três apareceram |
| 6 | Aceite só com subida, suíte, métrica e caminho da chamada (seção 7) | Aceite inclui as verificações operacionais abaixo | Os três primeiros achados da revisão passavam pelo aceite original |

### Revisão 1: por que 20 s

- **Mínimo:** a F2 síncrona leva cerca de 16 s. Um prazo menor cortaria respostas boas.
- **Máximo:** a aplicação desiste aos 25 s, e o gateway precisa terminar antes.
- **Sem repetir `timeout`:** duas tentativas de 20 s não cabem em 25 s. A segunda só trabalharia para ninguém.
- **Com `500` antes:** no piloto, a terceira tentativa começou 2,5 s depois da primeira. Se ela travar, o gateway encerra perto de 22,5 s (cálculo).

A política de não repetir `timeout` funcionou no ambiente temporário, com prazos menores. O valor de 20 s ainda não foi executado. Ele entra na configuração até o passo 2 e só é aceito se a F2 responder com o mesmo texto e se, com o provider em `timeout`, houver uma única chamada e nenhuma outra depois do erro.

O que esse prazo **não** resolve:

- A F1 e a F4 ainda esperam cerca de 20 s por um provider travado. Prazos por capacidade ficam para depois da tag.
- Depois de duas recusas por `429`, cuja espera é maior, uma terceira tentativa travada pode passar dos 25 s.
- O prazo vale por chamada. O relatório do mês continua em `504`, e a aplicação segue processando os lotes depois dele.
- O provider pode concluir e cobrar uma chamada que o gateway abandonou. Isso foi visto no modo `slow`.

**Atualização de 22/12/2026, no passo 2 (commit `4335bf8`).** O prazo de 20 s foi executado e aceito. A F2 respondeu em 16,0 s e a suíte, que compara o texto, passou. Com o provider em `timeout`, houve uma única chamada, `500` em 20,3 s e nenhuma chamada nova 30 s depois.

**Limite conhecido.** O LiteLLM escolhe o número de repetições pelo primeiro erro. Se vier um `500` e depois um `timeout`, ele repete o `timeout`: as chamadas começaram em 0, 0,9 e 22,1 s, e a terceira ficou aberta depois dos 25 s da aplicação. O cálculo de 22,5 s acima, portanto, só vale quando é a terceira tentativa que trava. No pior caso há uma chamada extra de até 20 s. Não se achou opção de configuração que evite isso, e o limite foi aceito.

### Revisão 3: o que a métrica julga em cada passo

| Momento | A métrica consegue julgar | Não consegue julgar |
|---|---|---|
| Passos 1 e 2 | Se a feature deixou `llm` e `config`, se só `main` importa `gateway`, se surgiu componente novo na zona de dor | Progresso pelo D. No passo 2, `llm` deve chegar a I = 0,50 e sair da zona de dor só porque perdeu dependentes: ele continua concreto e com SDK de provider |
| Passo 3 | O D do conjunto: `llm` e `config` não existem mais | Comportamento e tempo, que são da suíte e das medições |
| Passo 4 | O critério de pronto da métrica | Ausência de chaves e uso exclusivo do gateway, que têm verificação própria |

A subida do D de uma feature migrada para 0,33 é esperada e não rejeita a entrega.

### Revisão 6: verificações acrescentadas ao aceite

- **Mudou a configuração do gateway:** executar `docker compose restart gateway` e esperar ficar saudável (cerca de 11 s no piloto) antes da suíte. Sem isso, os testes podem passar contra a configuração antiga.
- **Mudou a criação de chaves ou o compose:** subir com volume vazio, com volume existente e com a chave da aplicação trocada. Nos três casos a F1 precisa responder `200`.
- **Script de chaves com falha:** o `gateway` não pode ficar saudável.
- **Atualização de 23/12/2026:** a subida com a chave da aplicação trocada saiu do aceite (entrega 7).
- **Todo passo:** com `error_500`, contar três chamadas da feature migrada em `/admin/calls`. Com o `gateway` parado, ela falha e o registro não cresce.

A ordem da escala não muda. As correções vêm antes do passo 1.

## 10. Registro do handoff

O agente usado é o Claude Code, com dois papéis: um agente implementa, e outro revisa sem acesso ao raciocínio do primeiro. Cada entrega decidida, aceita ou rejeitada, ganha uma subseção no fim desta seção, com os mesmos quatro campos. Os registros anteriores não são reescritos.

### Entrega 1: piloto de `classification` (22/12/2026, commit `2aaaf77`)

**Pedido.** Executar só o escopo da seção 5: a porta `LanguageModel`, o adaptador `gateway`, a migração de `classification`, a montagem em `main` e os serviços no compose. Responder com evidência às dez perguntas e às três hipóteses.

**Verificações.** O revisor executou de novo, sem usar o relato de quem implementou como prova:

| Verificação | Resultado |
|---|---|
| Suíte de caracterização | 42 de 42, sem alteração nos testes |
| Métrica | Igual à projeção |
| `error_500` | Três tentativas, todas do gateway |
| `gateway` parado | A F1 falha e nada chega ao provider |
| Troca de modelo | Só o `gateway` reiniciou |

**Resultado.** Código aceito, com cinco achados não bloqueantes (seção 8). Testes e métrica não apontaram nenhum deles: vieram da revisão.

**Decisão.** Ajustar e seguir. Três achados são corrigidos antes do passo 1, um virou a revisão 1 e outro fica registrado como limite conhecido.

### Como as entregas seguintes foram aceitas

As entregas 2 a 6 são de 22/12/2026. Quem conduziu foi outra instância do Claude Code, orientada pelo responsável do projeto. Nos passos 1 a 4, ela executou o aceite de novo antes de cada commit, e o relato do agente não contou como prova. A entrega 2 é a exceção, descrita abaixo.

### Entrega 2: correções do gateway (commit `fcbadab`)

**Pedido.** Corrigir os três achados da revisão do piloto marcados para antes da escala (seção 8).

**Verificações.** Quem conduziu leu o diff, mas não executou as verificações de novo antes do commit. Os resultados abaixo são relato do agente:

| Verificação | Resultado relatado |
|---|---|
| Subida do zero | Saudável em 23 s |
| Chave da aplicação trocada no `.env` | A nova responde `200`; a antiga, `401` |
| Falha forçada no script de chaves | A subida termina com erro em 9 s, com o motivo no log |
| Suíte de caracterização | 42 de 42 |

O agente repetiu a subida do zero e a troca de chave no passo 4. Quem conduziu repetiu só a subida do zero, também no passo 4.

**Resultado.** O `gateway` só fica saudável depois de aplicar as chaves, e trocar a chave não impede mais a subida. O terceiro achado foi resolvido com instrução no README: o `up` continua sem reiniciar o `gateway` quando só a configuração muda.

**Decisão.** Aceita pela leitura do diff, com aceite mais fraco que o da seção 7.

### Entrega 3: passo 1, `extraction` (commit `737d0d3`)

**Pedido.** Migrar a F4 para a porta `LanguageModel` e retirar de `llm` a função da OpenAI.

**Verificações.**

| Verificação | Resultado |
|---|---|
| Suíte de caracterização | 42 de 42 |
| Métrica | Igual à projeção: `config` com Ca 4; `llm` com Ca 2 e D 0,67 |
| F4 em modo normal | `200` em 1,13 s, uma chamada |
| `error_500` | `500` em 4,6 s, três chamadas |
| `gateway` parado | `500`, nenhuma chamada ao provider |

**Resultado.** O padrão do piloto se repetiu sem mudança na porta.

**Decisão.** Aceita.

### Entrega 4: passo 2, `suggestion` e prazo de 20 s (commit `4335bf8`)

**Pedido.** Migrar a F2 e aplicar a revisão 1: prazo de 20 s por tentativa, sem repetir `timeout`.

**Verificações.**

| Verificação | Resultado |
|---|---|
| Suíte de caracterização | 42 de 42 |
| Métrica | Igual à projeção: `config` com Ca 3; `llm` com Ca 1 e D 0,50 |
| F2 em modo normal | `200` em 16,0 s, uma chamada |
| `error_500` | `500` em 4,6 s, três chamadas |
| Anthropic em `timeout` | `500` em 20,3 s, uma chamada, nenhuma nova 30 s depois |
| `gateway` parado | `500`, nenhuma chamada ao provider |

**Resultado.** `llm` saiu da zona de dor só por perder dependentes, como a revisão 3 previa; isso não conta como progresso. O agente achou um caso que o prazo não cobre: `500` seguido de `timeout` (revisão 1).

**Decisão.** Aceita, com esse caso registrado como limite conhecido.

### Entrega 5: passo 3, `tickets` e `report` (commit `04cff47`)

**Pedido.** Criar a porta `TicketSource`, migrar a F3 para as duas portas e apagar `llm` e `config`.

**Verificações.**

| Verificação | Resultado |
|---|---|
| Suíte de caracterização | 42 de 42 |
| Métrica | Igual à projeção da seção 2; `llm` e `config` não existem mais |
| Um lote | 9,9 s |
| Dois lotes | 17,9 s, duas chamadas |
| `error_500` | `500` em 4,7 s, três chamadas |
| `gateway` parado | `500`, nenhuma chamada ao provider |

**Resultado.** As quatro features dependem só de `ports` e `schemas`, o que confirma a hipótese 2. Só `schemas`, a exceção prevista, está na zona de dor.

**Decisão.** Aceita.

### Entrega 6: passo 4, limpeza (commit `d1c4077`)

**Pedido.** Retirar da aplicação as chaves dos providers e a dependência `anthropic`, e conferir o critério de pronto.

**Verificações.**

| Verificação | Resultado |
|---|---|
| Subida do zero | Sucesso |
| Suíte de caracterização | 42 de 42 |
| Métrica | Inalterada em relação ao passo 3 |
| Modelos físicos e chaves em `app/` | Buscas da seção 4 vazias |
| Ambiente do `app` | Só endereço e chave do gateway e caminho dos tickets |

**Resultado.** O agente apontou, sem mexer, que o `app` ainda dependia do `provider-fake` na ordem de subida. Quem conduziu moveu a dependência para o `gateway` e repetiu o aceite do zero. O pacote `openai` continua na aplicação, como cliente do gateway.

**Decisão.** Aceita.

### Entrega 7: revisão do conjunto e ajustes finais (23/12/2026)

**Pedido.** Revisar tudo o que mudou desde a `v1-coupled`, num clone limpo, por um agente sem acesso ao raciocínio de quem implementou. Corrigir o que valesse corrigir antes da tag.

**Verificações do revisor.** Suíte 42 de 42 no clone. A v1 e a v2 lado a lado deram respostas idênticas em 36 entradas incomuns e em três relatórios de um dia. Foram feitas 120 requisições simultâneas, todas com `200`.

**Resultado.** Nada bloqueou a tag. Os achados e o destino de cada um:

| Achado | Destino |
|---|---|
| Quem vem da `v1-coupled` com o `.env` antigo não consegue subir a versão atual | README manda recomeçar do zero ao trocar de tag |
| Erro logo no início do script de chaves prende a subida por 3 min | `init: true` no `gateway` |
| Chave fora do formato é recusada sem explicação no log | Formato documentado no `.env.example` |
| Ao trocar a chave da aplicação, a antiga é apagada antes de a nova ser aceita | Troca de chave retirada (abaixo) |
| Texto vazio do modelo na F2: `200` na v1, erro na v2 | Aceito: só apareceu com um provider substituto; o `provider-fake` não gera esse caso |

**Correção rejeitada.** A primeira correção da troca de chave cresceu, e a revisão seguinte achou nela um caso novo de chave que nunca era revogada. O requisito é criar as chaves sem passo manual, não trocá-las com o banco em uso. O script voltou à versão do piloto, que só cria ou atualiza. Para usar outra chave, recomeça-se com `docker compose down -v`.

**Decisão.** Aceita. Quem conduziu repetiu a subida do zero, a subida repetida, o reinício do `gateway`, a passagem da `v1-coupled` para a versão atual num clone, a suíte e a métrica.
