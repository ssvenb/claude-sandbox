#!/bin/sh
# Runs as 'node' (invoked from entrypoint.sh via `setpriv`).
set -e

# setpriv kept HOME=/root; reset it so gh/claude use the node home dir.
export HOME=/home/node

# shellcheck source=src/contract/container/plugins.sh
. /usr/local/lib/sandbox/plugins.sh
# shellcheck source=src/contract/container/agents.sh
. /usr/local/lib/sandbox/agents.sh
# shellcheck source=src/contract/container/credential-proxy.sh
. /usr/local/lib/sandbox/credential-proxy.sh

# Plugins append briefing lines here; the joined text is handed to the agent's launch.sh. This
# script's stdout is NOT visible to the agent, so context that must reach it travels this way.
# It opens with the briefing of the role the run takes (roles.json), the rules its agent works by.
AGENT_PROMPT_FILE=$(mktemp)
export AGENT_PROMPT_FILE
[ -z "${ROLE_BRIEFING:-}" ] || printf '%s\n' "$ROLE_BRIEFING" >"$AGENT_PROMPT_FILE"
unset ROLE_BRIEFING

# The host's credential proxies first (their routes: the project's APIs, the agent's own model), so
# every stage after may reach them.
credential_proxy_forward

# The agent seeds its own config first, then the plugins authenticate, provision /workspace and
# set up guardrails. With every plugin off, /workspace is simply an empty directory.
agent_run_stage agent-init
plugin_run_stage agent-init

cd /workspace

AGENT_PROMPT=$(cat "$AGENT_PROMPT_FILE")
export AGENT_PROMPT
rm -f "$AGENT_PROMPT_FILE"

# launch.sh turns $AGENT_PROMPT into the right flags and honours $AGENT_LAUNCH_CMD, which a plugin
# may have replaced with a wrapper.
agent_run_stage launch
