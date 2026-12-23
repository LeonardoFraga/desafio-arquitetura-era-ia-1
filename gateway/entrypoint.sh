#!/bin/sh
set -eu
# O /tmp sobrevive ao docker compose restart.
rm -f /tmp/keys-ready
# O PID 1 é o init do Compose, que repassa o sinal ao LiteLLM.
(python /gateway/create_keys.py && touch /tmp/keys-ready || kill 1) &
# Acima dos 5 s em que o cliente da aplicação descarta conexões ociosas: quem fecha é ele.
exec litellm --config /gateway/config.yaml --port 4000 --keepalive_timeout 60
