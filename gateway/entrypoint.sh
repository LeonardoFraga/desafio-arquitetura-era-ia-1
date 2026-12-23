#!/bin/sh
set -eu
# O /tmp sobrevive ao docker compose restart.
rm -f /tmp/keys-ready
# O PID 1 é o init do Compose, que repassa o sinal ao LiteLLM.
(python /gateway/create_keys.py && touch /tmp/keys-ready || kill 1) &
exec litellm --config /gateway/config.yaml --port 4000
