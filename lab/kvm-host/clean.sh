#!/bin/bash
# clean.sh [--images]: removes what the lab's probes have left, by the exact names that they noted in /tmp/kvmlab-<uid> before they made each thing (host.py, clean()), and the SSH keys there.
# Each probe's run ends with it (run-on-host.sh). --images: the lab's three images too, by their exact names.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
if [ "${1:-}" = --images ]; then for i in claude-sandbox-kvmlab claude-sandbox-lab-dind kvmlab-base; do sudo docker image inspect "$i" >/dev/null 2>&1 && sudo docker rmi "$i" >/dev/null && echo "removed $i"; done; fi
[ -d "/tmp/kvmlab-$(id -u)" ] || { echo "clean: the lab has noted nothing"; exit 0; }
PY=$(command -v python3.13 || command -v python3); "$PY" -c 'import ssl; exit(not ssl.HAS_PSK)' 2>/dev/null || PY=$(cd "$HERE/../.." && pwd)/.venv/bin/python
exec "$PY" -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import host; sys.exit(not host.clean())' "$HERE"
