# shellcheck shell=sh
# Layer 3, the agent service, container side: how plugins reach the agent without knowing which
# agent runs, and the agent what they said without knowing which plugins did. Sourced by the plugin
# and agent interfaces (as root, then as node).
#
#   a plugin says                           the agent gets
#   agent_brief [TEXT...]                   $AGENT_PROMPT: its briefing, which the role's opens.
#     (or its stdin)                        A stage's stdout is NOT visible to the agent, so what it
#                                           must know travels this way (agent_briefing_is_open:
#                                           whether there is an agent to tell)
#   agent_settings_add FILE...              its managed policy: the fragments merged over
#                                           settings-base.json, where it reads one (agent_settings_write)
#   agent_launch_wrap COMMAND               $AGENT_LAUNCH_CMD: what starts it instead of its own binary
#   agent_mcp_server NAME COMMAND [ARG...]  $AGENT_MCP_SERVERS: stdio MCP servers, {NAME: {command,
#                                           args}}, whose tools it is given: what a plugin offers it
#                                           to call, which its briefing then need not describe
#                                           (mcp_tools.py, beside this file, is how a plugin writes one)
#
#   the agent says (the agent interface)    a plugin reads
#   agent_identity_set FIELD VALUE          agent_identity FIELD: name, gitName, gitEmail, branchPrefix
#
# The host's half (../host/agent-service.sh) carries the agent's home and whether a plugin brings
# its credentials. chat-bridge.mjs, beside this file, is how an agent's chat bridge finds its SDK and
# its CLI (the wire a bridge speaks is the sandbox service's chat-wire.mjs).

if [ -z "${_SANDBOX_AGENT_SERVICE_SH:-}" ]; then
_SANDBOX_AGENT_SERVICE_SH=1
# shellcheck source=src/common/container/output.sh
. "${SANDBOX_LIB:-/usr/local/lib/sandbox}/common/container/output.sh"  # warn and die (LOG-40)

_AGENT_SERVICE_DIR="${SANDBOX_LIB:-/usr/local/lib/sandbox}/services/agent/container"

# --- the briefing ----------------------------------------------------------------------------

# agent_briefing_open [TEXT]: start the briefing, with TEXT (the role's) first. Until
# agent_briefing_close it is the file $AGENT_PROMPT_FILE, which agent_brief appends to.
agent_briefing_open() {
  AGENT_PROMPT_FILE=$(mktemp)
  export AGENT_PROMPT_FILE
  [ -z "${1:-}" ] || printf '%s\n' "$1" >"$AGENT_PROMPT_FILE"
}

# agent_briefing_is_open: whether there is a briefing to add to: an agent to tell.
agent_briefing_is_open() { [ -n "${AGENT_PROMPT_FILE:-}" ]; }

# agent_brief [TEXT...]: add to the briefing, each TEXT a line; without arguments, its stdin.
# Where no briefing is open (a container with no agent in it), what is said goes nowhere.
agent_brief() {
  if ! agent_briefing_is_open; then
    [ $# -gt 0 ] || cat >/dev/null
  elif [ $# -gt 0 ]; then
    printf '%s\n' "$@" >>"$AGENT_PROMPT_FILE"
  else
    cat >>"$AGENT_PROMPT_FILE"
  fi
}

# agent_briefing_close: the briefing is complete: $AGENT_PROMPT holds it, for the agent's launch.
agent_briefing_close() {
  AGENT_PROMPT=$(cat "$AGENT_PROMPT_FILE")
  export AGENT_PROMPT
  rm -f "$AGENT_PROMPT_FILE"
  unset AGENT_PROMPT_FILE
}

# --- the launch command ----------------------------------------------------------------------

# agent_launch_wrap COMMAND: the agent is started by COMMAND (split into words) instead of its
# own binary: a wrapper that ends up running it.
agent_launch_wrap() {
  AGENT_LAUNCH_CMD=$1
  export AGENT_LAUNCH_CMD
}

# --- the tools it is given -------------------------------------------------------------------

# agent_mcp_server [--timeout SECONDS] NAME COMMAND [ARG...]: the agent gets the stdio MCP server
# COMMAND ARG... as NAME (the agent's launch turns $AGENT_MCP_SERVERS into its own config). With
# --timeout, the agent waits that long for one of its tool calls before it gives up on it (a long
# poll's tool): `timeout`, in milliseconds, as the agents' configs take it. A second one of a name
# replaces the first.
agent_mcp_server() {
  _agent_mcp_timeout=null
  if [ "${1:-}" = --timeout ]; then
    case ${2:-} in ''|*[!0-9]*) die "agent service: agent_mcp_server: --timeout takes seconds, got '${2:-}'" ;; esac
    _agent_mcp_timeout=$(($2 * 1000))
    shift 2
  fi
  case ${1:-} in ''|*[!A-Za-z0-9_-]*) die "agent service: agent_mcp_server: '${1:-}' is not a server's name" ;; esac
  [ -n "${2:-}" ] || die "agent service: agent_mcp_server: $1 has no command"
  _agent_mcp_name=$1
  shift
  AGENT_MCP_SERVERS=$(jq -cn --argjson servers "${AGENT_MCP_SERVERS:-"{}"}" --arg name "$_agent_mcp_name" --argjson timeout "$_agent_mcp_timeout" \
    '$servers + {($name): ({command: $ARGS.positional[0], args: $ARGS.positional[1:]} + if $timeout then {timeout: $timeout} else {} end)}' \
    --args -- "$@") || return 1
  export AGENT_MCP_SERVERS
  unset _agent_mcp_name _agent_mcp_timeout
}

# agent_mcp_tool_limit [SECONDS]: with SECONDS (an agent's own stage), the agent gives an MCP tool call
# at most that long, and no server's config (--timeout) raises it; without, prints that limit ("" for
# none), for a plugin whose tool is a long poll to keep within it. $AGENT_MCP_TOOL_TIMEOUT holds it.
agent_mcp_tool_limit() {
  if [ $# -eq 0 ]; then
    printf '%s' "${AGENT_MCP_TOOL_TIMEOUT:-}"
    return 0
  fi
  case $1 in ''|*[!0-9]*) die "agent service: agent_mcp_tool_limit: takes seconds, got '$1'" ;; esac
  AGENT_MCP_TOOL_TIMEOUT=$1
  export AGENT_MCP_TOOL_TIMEOUT
}

# --- the managed settings --------------------------------------------------------------------

# agent_settings_add FILE...: fragments of the agent's managed policy (JSON objects), in order.
AGENT_SETTINGS_FRAGMENTS=""
agent_settings_add() {
  for _agent_fragment in "$@"; do
    AGENT_SETTINGS_FRAGMENTS="$AGENT_SETTINGS_FRAGMENTS $_agent_fragment"
  done
  unset _agent_fragment
}

# agent_settings_write TARGET: the fragments merged over the base policy, at the path the agent
# reads its managed settings from. Read-only: a guardrail the agent does not edit by accident.
agent_settings_write() {
  mkdir -p "$(dirname "$1")"
  # shellcheck disable=SC2086  # word splitting is intended: one argument per fragment
  python3 "$_AGENT_SERVICE_DIR/merge-settings.py" \
    "$_AGENT_SERVICE_DIR/settings-base.json" $AGENT_SETTINGS_FRAGMENTS >"$1"
  chmod 444 "$1"
}

# --- who the agent is ------------------------------------------------------------------------

# agent_identity_set FIELD VALUE / agent_identity FIELD: what the agent's manifest says of it, for
# a plugin that works in its name (git-workspace's commits and branch): name, gitName, gitEmail,
# branchPrefix. A field the agent leaves out is empty.
agent_identity_set() {
  case $1 in ''|*[!A-Za-z0-9]*) die "agent service: agent_identity_set: '$1' is not a field's name" ;; esac
  eval "AGENT_IDENTITY_$1=\$2; export AGENT_IDENTITY_$1"
}
agent_identity() {
  case $1 in ''|*[!A-Za-z0-9]*) die "agent service: agent_identity: '$1' is not a field's name" ;; esac
  eval "printf '%s' \"\${AGENT_IDENTITY_$1:-}\""
}

fi
