#!/bin/sh
set -eu
# O /tmp sobrevive ao docker compose restart.
rm -f /tmp/keys-ready
(python /gateway/create_keys.py && touch /tmp/keys-ready || kill 1) &
exec litellm --config /gateway/config.yaml --port 4000
