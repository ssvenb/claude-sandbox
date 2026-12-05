#!/bin/sh
# Build and launch a coding-agent sandbox container. Runs on YOUR machine, where the long-lived
# credentials stay; the container only ever receives what the agent and the enabled plugins hand it.
#
#   run.sh [--resume <RUN_ID> | --run-id <RUN_ID> | --web | --web-action <PLUGIN> <ACTION> <ARG>]
#          [--project NAME | --group NAME] [--role ROLE] [--branch BRANCH] [--task TEXT] [--chat] [--parent RUN_ID] [--set NAME=VALUE]…
#
# This is the command line driver: the launcher of the driver interface (src/interfaces/driver/host,
# Python; the plugins' and the agent's host.sh and web.sh are bash, sourced by its stage.sh), which
# the web UI's server (drivers/web) uses too. It runs in this checkout's uv environment (.venv, which
# ./install.sh creates, and the first run does if it is missing) — exec'd directly rather than
# through `uv run`, so the run is this one process: its pid, its signals, its exit status.
# readlink: the checkout's run.sh is a link to this file, and install.sh links it into ~/.local/bin
# as `claude-sandbox`.
here=$(dirname "$(readlink -f "$0")")/../..
if [ ! -x "$here/.venv/bin/python" ]; then
  command -v uv >/dev/null || { echo "❌ uv is required (https://docs.astral.sh/uv/): run $here/install.sh" >&2; exit 1; }
  uv sync --project "$here" --frozen --no-dev >&2 || exit 1
fi
SANDBOX_RUN_SH=$0 exec "$here/.venv/bin/python" "$here/drivers/cli/main.py" "$@"
