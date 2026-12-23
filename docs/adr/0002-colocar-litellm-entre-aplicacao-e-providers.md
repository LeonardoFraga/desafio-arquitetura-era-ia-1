# 0002. Colocar o LiteLLM Proxy entre a aplicação e os providers

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

Na `v1-coupled`, a aplicação guarda as chaves dos dois providers, os nomes dos modelos e dois formatos de API. Trocar um modelo exige reconstruir a imagem. Com um provider em `error_500`, duas das quatro features respondem `500`. Os módulos que concentram isso, `llm` e `config`, têm D de 0,80 e 1,00.

É preciso um lugar único para credenciais, escolha de modelo, custo, limites e resiliência. Ele deve rodar localmente no compose, sem serviço externo.

## Opções consideradas

1. **Chamar os SDKs direto da aplicação**, como na v1. Não acrescenta serviço, mas mantém chaves e modelos na aplicação e obriga a escrever nela fallback, orçamento e limites.
2. **LiteLLM Proxy v1.102.1.** Tem prazo por destino, retry por tipo de erro e fallback por nome lógico. O README do `provider-fake` traz uma configuração testada com essa versão. Exige um Postgres para as chaves ([ADR 0003](0003-usar-postgres-para-as-chaves-do-gateway.md)) e um script para criá-las.
3. **Bifrost.** Comparado **só por documentação**, sem execução. Guarda o estado em SQLite por padrão, o que dispensaria o Postgres, e declara chaves em arquivo. Retry e prazo são configurados por provider, enquanto aqui os prazos mudam por feature. Não há evidência dele com o provider simulado.

## Decisão

Usar o **LiteLLM Proxy v1.102.1** como serviço `gateway`. A aplicação chama só o gateway, com nomes lógicos e uma chave dele. O gateway chama os providers. O prazo por destino e a configuração já testada contra este provider pesaram mais que o custo do Postgres.

O caminho é cliente → `edge` → `app` → `gateway` → provider. O gateway não publica porta no host.

## Consequências

- As chaves dos providers saem da aplicação, e trocar de modelo passa a ser configuração ([ADR 0004](0004-pedir-capacidades-logicas.md)).
- O gateway é um ponto único de falha: com ele parado, a F1 respondeu `503` em 0,01 s, sem nenhuma chamada ao provider.
- O custo em tempo é pequeno: 0,012 s a mais na mediana de 20 chamadas. Em memória, o serviço ocupou 535 MiB após a subida.
- `docker compose up` não reinicia o gateway quando só a configuração muda. É preciso `docker compose restart gateway`.

Limitações encontradas na v1.102.1 e onde cada uma foi resolvida:

| Limitação | Onde foi resolvida |
|---|---|
| O número de repetições é definido pelo primeiro erro: um `500` seguido de travamento repete e espera de novo | Aplicação: prazo total por feature |
| Em streaming, com fallbacks em lista, dois `large` lentos levam a erro sem tentar o `mini` | Gateway: fallback em cadeia, em `config.yaml` |
| O erro final traz o status da última falha (`500`, `408` ou `429`) | Aplicação: `gateway.py` converte todos em um único erro |
| Não há fallback depois do primeiro texto do stream | Aplicação: evento `error` no stream |
| O preço dos modelos simulados é desconhecido, e o custo seria zero | Gateway: preços em `config.yaml` |
| Regravar a duração do orçamento de uma chave adia a virada do mês | Gateway: `create_keys.py` só grava o que mudou |
| O gateway fecha conexões ociosas aos 5 s, o mesmo prazo do cliente da aplicação, e uma chamada nesse instante virava `503` | Gateway: `--keepalive_timeout 60`, em `entrypoint.sh` |
| Sem streaming, o gateway continua a cadeia depois que a aplicação desiste | Não resolvida. Os prazos por destino limitam a sobra |

## Evidência

- `docker compose exec app env` mostra `GATEWAY_URL` e `GATEWAY_API_KEY`, e nenhuma chave de provider.
- `grep -rE "gpt-fake|claude-fake|FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY" app/` não retorna nada.
- Com `docker compose stop gateway`, a F1 responde `503` e `/admin/calls` não cresce.
- As limitações de retry e fallback têm os tempos e as tentativas medidos no [ADR 0006](0006-definir-fallback-por-feature.md).
