#!/bin/bash
# ASM-88: no KVM and no Docker needed. The repository's own plugin data service as a process of this machine, with a HOME and a key of the lab's, at its port (17813): run it where no stack of yours has it.
# Needs the checkout's environment (./install.sh --yes --dev --no-launchers). About 3 minutes: 1000 VMs held 0.1 s, two at a time, take 50 s at the least.
set -eu
cd "$(dirname "$0")"; ROOT=$(cd ../.. && pwd); W=$(mktemp -d); PY=$ROOT/.venv/bin/python
mkdir -p "$W/.local/state/claude-sandbox/plugin-data"; head -c 32 /dev/urandom > "$W/.local/state/claude-sandbox/service.key"; chmod 600 "$W/.local/state/claude-sandbox/service.key"; chmod -R go= "$W/.local"
HOME=$W "$PY" "$ROOT/src/services/plugin_data/host/daemon.py" > "$W/daemon.log" 2>&1 & D=$!
trap 'kill $D 2>/dev/null || true; rm -rf "$W"' EXIT
export LAB_KEY=$W/.local/state/claude-sandbox/service.key PYTHONDONTWRITEBYTECODE=1
for i in $(seq 50); do (exec 3<>/dev/tcp/127.0.0.1/17813) 2>/dev/null && break; kill -0 $D || { cat "$W/daemon.log"; exit 1; }; sleep 0.2; done
{ echo "# $(date -u +%FT%TZ) $("$PY" --version), kernel $(uname -r), $(nproc) CPUs, the service of commit $(git -C "$ROOT" log -1 --format=%h -- src)"
  s=0
  "$PY" claims.py kill || s=1; "$PY" claims.py rank 20 || s=1; "$PY" claims.py count "${ASKS:-100}" || s=1; echo "exit $s"; } 2>&1 | tee results/run.log
