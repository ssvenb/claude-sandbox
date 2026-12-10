# shellcheck shell=bash
# Layer 4, the agent interface, host side: what an agent's home.sh and host.sh are sourced with,
# and what sources them. Sourced by the driver interface's stage.sh (bash, on YOUR machine). Which
# agent runs, and the version its image installs, is agents.py's, beside this file: AGENT and
# AGENT_DIR come from there.
#
# An agent is a directory under agents/ packaging one CLI coding agent. Exactly one runs per
# container; $AGENT picks it.
#
#   agent.json     manifest, read by agents.py before anything else
#   install.sh     root, at image build — installs the CLI (only the selected agent's runs)
#   home.sh        sourced here, on the host, BEFORE the plugins' host stages — mounts the agent's
#                  home; a container beside the sandbox may take it too (the agent service's
#                  AGENT_HOME_SPEC)
#   host.sh        sourced here, on the host — validates credentials, adds to SANDBOX_SPEC
#   agent-init.sh  sourced in the container as 'node' — seeds the agent's own config
#   launch.sh      sourced in the container as 'node' — execs the agent with $AGENT_PROMPT
#   after-sign-in.sh  run by sh on the host by a driver once its `signIn` succeeded — e.g. hands
#                  the new login to the runs still going
#   forget-run.sh  run by sh on the host by a driver once a run is gone for good (RUN_ID set) —
#                  deletes what home.sh keeps of the run on this machine
#
# Its scripts use the sandbox service's stage helpers (die, pass_env, pass_mount, …) and the services (layer 3): the
# credential proxy for its model's API, the agent service for what plugins say to it. An agent
# never calls a plugin.

# shellcheck source=src/services/sandbox/host/spec.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/sandbox/host/spec.sh"
# shellcheck source=src/services/agent/host/agent-service.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/agent/host/agent-service.sh"
# shellcheck source=src/services/credentials/host/credentials.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/credentials/host/credentials.sh"
# shellcheck source=src/services/credproxy/host/credential-proxy.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/credproxy/host/credential-proxy.sh"

AGENT_ROOT="${AGENT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)/agents}"
AGENT="${AGENT:-claude}"
AGENT_DIR="${AGENT_DIR:-$AGENT_ROOT/$AGENT}"

agent_meta() { jq -r "$1" "$AGENT_DIR/agent.json"; }

# The agent's home (its config, never its login): what home.sh adds to SANDBOX_SPEC is handed the agent
# service too, for a sibling container of the run's (dev-server's demo) to take.
agent_home_stage() {
  local from=${#SANDBOX_SPEC[@]}
  # An agent hands the run's other containers nothing itself (no sibling_pass).
  spec_owner "$AGENT" "Agent '$AGENT'" no
  if [ -f "$AGENT_DIR/home.sh" ]; then
    # shellcheck disable=SC1091  # path resolved at runtime
    . "$AGENT_DIR/home.sh"
  fi
  spec_owner
  agent_home_handed ${SANDBOX_SPEC[@]+"${SANDBOX_SPEC[@]:$from}"}
}

agent_host_stage() {
  spec_owner "$AGENT" "Agent '$AGENT'" no
  if [ -f "$AGENT_DIR/host.sh" ]; then
    # shellcheck disable=SC1091  # path resolved at runtime
    . "$AGENT_DIR/host.sh"
  fi
  spec_owner
}
