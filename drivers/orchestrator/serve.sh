#!/bin/sh
# The orchestrator service (drivers/orchestrator/main.py), in this checkout's uv environment: what
# its systemd user unit (install.sh registers claude-sandbox-orchestrator.service) or you start.
#   serve.sh [--root DIR]
here=$(dirname "$(readlink -f "$0")")/../..
if [ ! -x "$here/.venv/bin/python" ]; then
  command -v uv >/dev/null || { echo "❌ uv is required (https://docs.astral.sh/uv/): run $here/install.sh" >&2; exit 1; }
  uv sync --project "$here" --frozen --no-dev >&2 || exit 1
fi
exec "$here/.venv/bin/python" "$here/drivers/orchestrator/main.py" "$@"
