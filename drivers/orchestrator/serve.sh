#!/bin/sh
# The delegation service (drivers/orchestrator/main.py), in this checkout's uv environment: what its
# systemd user unit claude-sandbox-orchestrator.service (install.sh registers it) runs. No arguments:
# it listens at $HOME/.local/state/claude-sandbox/delegation/daemon.sock (ORC-59).
here=$(dirname "$(readlink -f "$0")")/../..
if [ ! -x "$here/.venv/bin/python" ]; then
  command -v uv >/dev/null || { echo "❌ delegation service: uv is required (https://docs.astral.sh/uv/): run $here/install.sh" >&2; exit 1; }
  uv sync --project "$here" --frozen --no-dev >&2 || exit 1
fi
exec "$here/.venv/bin/python" "$here/drivers/orchestrator/main.py" "$@"
