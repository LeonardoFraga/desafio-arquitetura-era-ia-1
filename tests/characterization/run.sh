#!/bin/sh
set -eu
suite=$(cd "$(dirname "$0")" && pwd)

edge=$(docker compose -f "$suite/../../compose.yaml" ps -q --status running edge)
if [ -z "$edge" ]; then
    echo "A borda não está no ar. Suba o ambiente com: docker compose up -d --build --wait" >&2
    exit 2
fi

docker build -q -t helpdesk-characterization "$suite" >/dev/null
# Na rede do container da borda, a porta publicada em localhost:8000 é a 80; vale igual em macOS e Linux.
exec docker run --rm --network "container:$edge" -e HELPDESK_URL=http://127.0.0.1:80 \
    -e PROVIDER_URL=http://provider-fake:8090 helpdesk-characterization "$@"
