# shellcheck shell=sh
# Layer 5, the driver interface, container side: the root stage of a run's boot, sourced by layer
# 2's entrypoint.sh as root. It is what puts the layers together in the image: it says which
# stages run and in which order, and calls only the plugin and agent interfaces (layer 4).

SANDBOX_LIB="${SANDBOX_LIB:-/usr/local/lib/sandbox}"
# shellcheck source=src/interfaces/plugin/container/plugins.sh
. "$SANDBOX_LIB/interfaces/plugin/container/plugins.sh"
# shellcheck source=src/interfaces/agent/container/agents.sh
. "$SANDBOX_LIB/interfaces/agent/container/agents.sh"

# The setup that needs root (a trust store, a daemon, packages, a device's group). Not a boundary:
# everything in the container is the agent's, root included (it has the docker group). Tokens
# derived from long-lived keys are minted on the host and arrive ready-made under /run/credentials
# (the credentials service).
plugin_run_stage root-init

# The agent's managed policy, composed from the enabled plugins' fragments.
plugin_settings_contribute
agent_settings_install
