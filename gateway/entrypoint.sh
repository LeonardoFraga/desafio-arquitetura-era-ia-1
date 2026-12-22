#!/bin/sh
set -eu
python /gateway/create_keys.py &
exec litellm --config /gateway/config.yaml --port 4000
