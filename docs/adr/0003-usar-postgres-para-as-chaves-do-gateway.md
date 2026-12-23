# 0003. Usar Postgres para as chaves do gateway

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

O requisito do gateway pede ao menos uma chave com orçamento e uma com limite de requisições, com recusa antes do provider. O orçamento só funciona se o gasto acumulado sobreviver a um reinício.

No LiteLLM, escolhido no [ADR 0002](0002-colocar-litellm-entre-aplicacao-e-providers.md), chaves virtuais exigem um banco Postgres, segundo a documentação. É por esse requisito, e só por ele, que existe o serviço `gateway-db`.

## Opções consideradas

1. **LiteLLM sem banco**, só com a chave mestra. Um serviço a menos, mas sem chaves virtuais, orçamento por chave ou separação entre a chave da aplicação e a de administração.
2. **Trocar para o Bifrost**, que usa SQLite por padrão, segundo a documentação. Reabre a escolha do gateway por causa de um serviço.
3. **Postgres dedicado ao gateway.**

## Decisão

Subir um **Postgres 17.11 dedicado**, o serviço `gateway-db`, com volume próprio. Só o gateway o acessa. A aplicação não o conhece nem guarda nada nele.

## Consequências

- As chaves e o gasto persistem. Depois de dois reinícios do gateway, o gasto da chave da aplicação continuou o mesmo (US$ 0,048222).
- **O banco é dependência das chamadas, não só da subida.** Com ele parado, a F1 ainda respondeu `200` logo depois, porque o gateway guarda a chave em cache. Com o cache expirado, perto de um minuto depois, F1, F2 e F4 passaram a responder `503`, em 1,3 a 4,6 s, sem chamada ao provider. Com o banco de volta, a F1 voltou a responder `200` em até 20 s, sem reiniciar o gateway.
- O gasto chega ao banco em lotes. Num encerramento abrupto do gateway logo após o gasto, o valor recente se perdeu. Vinte segundos depois do gasto, o mesmo encerramento não perdeu nada.
- É mais um serviço a operar. Ele ocupou de 37 a 43 MiB após a subida, e o `gateway` só inicia quando ele está saudável.
- `docker compose down -v` apaga as chaves e o gasto. A subida seguinte recria as chaves com gasto zero.

## Evidência

- `compose.yaml`: `DATABASE_URL` aparece só no serviço `gateway`, que depende de `gateway-db` saudável.
- A consulta `/key/info` do [ADR 0001](0001-limitar-gasto-mensal-com-ia.md#evidência), feita antes e depois de `docker compose restart gateway`, mostra o mesmo gasto. Espere cerca de 15 s após a última chamada, por causa da gravação em lotes.
- A dependência do banco se observa com `docker compose stop gateway-db`, seguido de chamadas à F1 por pouco mais de um minuto. `docker compose start gateway-db` desfaz a parada.
