# shellcheck shell=bash
# Layer 3, the agent service, host side: how plugins and the agent reach each other on YOUR
# machine without either knowing the other. A plugin never reads an agent's files or variables,
# and an agent's host.sh never reads a plugin's: what one has for the other goes through here.
# Sourced by the plugin and agent interfaces into the host stage's shell.
#
#   the agent says (the agent interface, for it)       a plugin reads
#   agent_home_handed <spec entry>...                  AGENT_HOME_SPEC: the agent's home (its config,
#                                                      never its login), for a container beside the sandbox
#   a plugin says                                      the agent reads
#   agent_auth_provide                                 agent_auth_provided: the plugin brings the
#                                                      agent's credentials, it needs none of its own
#
# The container's half (../container/agent-service.sh) carries the rest: the briefing, the managed
# settings, the launch command, who the agent is.

[ -z "${_SANDBOX_AGENT_SERVICE_SH:-}" ] || return 0
_SANDBOX_AGENT_SERVICE_SH=1

# The agent's home as it was handed the sandbox (spec entries: mounts, env), for a plugin that
# starts a container of the run's own beside it (dev-server's demo, with .agentHome true).
AGENT_HOME_SPEC=()
agent_home_handed() { AGENT_HOME_SPEC=("$@"); }

# agent_auth_provide: a plugin's host stage says it brings the agent's credentials (a proxy that
# authenticates the agent's requests): the agent's own host.sh then asks for none.
# AGENT_AUTH_PROVIDED=1 in the stage's environment says the same.
agent_auth_provide() { AGENT_AUTH_PROVIDED=1; }
agent_auth_provided() { [ "${AGENT_AUTH_PROVIDED:-0}" = 1 ]; }
