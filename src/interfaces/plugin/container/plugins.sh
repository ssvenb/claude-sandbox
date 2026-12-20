# shellcheck shell=sh
# Layer 4, the plugin interface, container side: what runs a plugin's container stages, and what
# they are sourced with. Sourced by the driver interface's boot stages (root, then node), and by a
# container beside the sandbox that runs some plugins' stages itself (dev-server's demo).
# $ENABLED_PLUGINS was already resolved and validated on the host; here we only run the stages.
#
# A root-init.sh or agent-init.sh reaches the agent through the agent service alone (agent_brief,
# agent_launch_wrap, agent_identity), and the host's credential proxies through theirs.

SANDBOX_LIB="${SANDBOX_LIB:-/usr/local/lib/sandbox}"
# warn and die, for this and every script it runs (LOG-41)
# shellcheck source=src/common/container/output.sh
. "$SANDBOX_LIB/common/container/output.sh"
# shellcheck source=src/services/agent/container/agent-service.sh
. "$SANDBOX_LIB/services/agent/container/agent-service.sh"
# shellcheck source=src/services/credproxy/container/credential-proxy.sh
. "$SANDBOX_LIB/services/credproxy/container/credential-proxy.sh"

# Run one lifecycle stage ("root-init" / "agent-init") across every enabled plugin, in order.
# Scripts are SOURCED, so their exports reach the rest of the boot sequence.
plugin_run_stage() {
  _stage="$1"
  for PLUGIN_NAME in ${ENABLED_PLUGINS:-}; do
    PLUGIN_DIR="/opt/plugins/$PLUGIN_NAME"
    if [ ! -d "$PLUGIN_DIR" ]; then
      warn "sandbox: unknown plugin '$PLUGIN_NAME': skipping it"
      continue
    fi
    if [ -f "$PLUGIN_DIR/$_stage.sh" ]; then
      export PLUGIN_NAME PLUGIN_DIR
      # shellcheck disable=SC1090  # path resolved at runtime
      . "$PLUGIN_DIR/$_stage.sh"
    fi
  done
  unset _stage PLUGIN_NAME PLUGIN_DIR
}

# The settings.json fragments contributed by enabled plugins, in order.
plugin_settings_files() {
  for _name in ${ENABLED_PLUGINS:-}; do
    [ -f "/opt/plugins/$_name/settings.json" ] && echo "/opt/plugins/$_name/settings.json"
  done
  unset _name
  return 0
}

# plugin_settings_contribute: hand those fragments to the agent service, which merges them into
# whatever managed policy the agent reads.
plugin_settings_contribute() {
  # shellcheck disable=SC2046  # word splitting is intended: one argument per fragment
  agent_settings_add $(plugin_settings_files)
}
