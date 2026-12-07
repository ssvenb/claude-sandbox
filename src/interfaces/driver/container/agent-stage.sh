# shellcheck shell=sh
# Layer 5, the driver interface, container side: the agent stage of a run's boot, sourced by layer
# 2's agent-setup.sh as 'node'. Like root-stage.sh, it only says which stages run and in which
# order, through the plugin and agent interfaces (layer 4). It ends by starting the agent.

SANDBOX_LIB="${SANDBOX_LIB:-/usr/local/lib/sandbox}"
# shellcheck source=src/interfaces/plugin/container/plugins.sh
. "$SANDBOX_LIB/interfaces/plugin/container/plugins.sh"
# shellcheck source=src/interfaces/agent/container/agents.sh
. "$SANDBOX_LIB/interfaces/agent/container/agents.sh"

# The briefing opens with the role's (roles.json: the rules its agent works by), which the driver
# handed the container as ROLE_BRIEFING.
agent_stage_open "${ROLE_BRIEFING:-}"
unset ROLE_BRIEFING

# A project with no repo (no REPO_URL) works in an empty repo of its own, no remote: the core's,
# whichever plugins run. A resumed run's (a mirrored /workspace) is kept: git init leaves it be.
if [ -z "${REPO_URL:-}" ]; then
  git init -q -b main /workspace
  echo "✅ Started an empty repository in /workspace (RUN_ID=${RUN_ID:-})"
fi

# The agent seeds its own config first, then the plugins authenticate, provision /workspace (a
# clone of REPO_URL) and set up guardrails.
agent_run_stage agent-init
plugin_run_stage agent-init

cd /workspace

agent_stage_launch
