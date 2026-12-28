# shellcheck shell=sh
# Layer 4, the agent interface, container side: what runs the agent's container stages, and what
# they are sourced with. Sourced by the driver interface's boot stages (root, then node).
# $AGENT was already resolved and validated on the host; here we only locate it and run its stages.
#
# The agent never reads a plugin's files: what plugins have for it arrives through the agent
# service (its briefing as $AGENT_PROMPT, its launch command as $AGENT_LAUNCH_CMD, its managed
# policy), and what plugins need of it is published there too (agent_identity).

SANDBOX_LIB="${SANDBOX_LIB:-/usr/local/lib/sandbox}"
# warn and die, for this and every script it runs (LOG-41)
# shellcheck source=src/common/container/output.sh
. "$SANDBOX_LIB/common/container/output.sh"
# shellcheck source=src/services/agent/container/agent-service.sh
. "$SANDBOX_LIB/services/agent/container/agent-service.sh"
# shellcheck source=src/services/credproxy/container/credential-proxy.sh
. "$SANDBOX_LIB/services/credproxy/container/credential-proxy.sh"

[ -n "${AGENT:-}" ] || die "sandbox: no agent is named (AGENT)"
AGENT_DIR="/opt/agents/$AGENT"
export AGENT AGENT_DIR

[ -f "$AGENT_DIR/agent.json" ] || die "sandbox: unknown agent '$AGENT': no manifest at $AGENT_DIR/agent.json"

agent_meta() { jq -r "$1" "$AGENT_DIR/agent.json"; }

# Who the agent is, for the plugins that work in its name (its commits, its branch).
agent_identity_set name "$AGENT"
agent_identity_set gitName "$(agent_meta '.git.name // empty')"
agent_identity_set gitEmail "$(agent_meta '.git.email // empty')"
agent_identity_set branchPrefix "$(agent_meta '.git.branchPrefix // empty')"

# Run one lifecycle stage ("agent-init" / "launch"). SOURCED, so exports reach the rest of boot.
agent_run_stage() {
  if [ -f "$AGENT_DIR/$1.sh" ]; then
    # shellcheck disable=SC1090  # path resolved at runtime
    . "$AGENT_DIR/$1.sh"
  fi
  return 0
}

# agent_settings_install: the managed policy (the base, and what was handed the agent service) at
# the path the agent's manifest names (managedSettings), if it reads one. Root-owned, outside
# /workspace and read-only: a guardrail the agent does not edit by accident, not one it could not
# get around.
agent_settings_install() {
  _agent_managed=$(agent_meta '.managedSettings // empty')
  [ -z "$_agent_managed" ] || agent_settings_write "$_agent_managed"
  unset _agent_managed
}

# agent_stage_open [ROLE_BRIEFING]: before any agent stage: the agent's briefing opens with the
# role's, and the host's credential proxies (their routes: the project's APIs, the agent's own
# model) are bridged, so every stage after may reach them, and the agent is told of them.
agent_stage_open() {
  agent_briefing_open "${1:-}"
  credential_proxy_forward
  [ -z "$CREDENTIAL_PROXY_BRIEFING" ] || agent_brief "$CREDENTIAL_PROXY_BRIEFING"
}

# agent_stage_launch: the briefing is complete: launch.sh turns $AGENT_PROMPT into the right flags
# and honours $AGENT_LAUNCH_CMD, which a plugin may have replaced with a wrapper.
agent_stage_launch() {
  agent_briefing_close
  agent_run_stage launch
}
