#!/bin/bash
# What 053a's image and run need of the product, taken from this checkout: sandbox-src (not committed), and the held proxy.
set -eu
cd "$(dirname "$0")"; R=$(cd ../.. && pwd); H=${HOLD:-/tmp/poc/hold}
rm -rf sandbox-src; mkdir sandbox-src; tar -C "$R/src" --exclude tests --exclude spec --exclude __pycache__ -cf - services/interface services/credproxy/container common | tar -C sandbox-src -xf -
mkdir -p "$H"; rm -f "$H"/*; cd "$R"
HOLD=$H nohup uv run --no-sync pytest -q -s lab/053a-claude-through-our-proxy/hold_proxy.py > "$H.out" 2>&1 &
for i in $(seq 40); do [ -s "$H/port" ] && break; sleep 1; done
echo "PROXY=$(hostname -I | cut -d' ' -f1):$(cat "$H/port") TOKENFILE=$H/token   (stop it: touch $H/stop)"
