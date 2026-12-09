# shellcheck shell=bash
# Host stage: Claude Code's credentials stay on this machine. Runs after the plugin host stage, so
# home.sh (your ~/.claude, CLAUDE_HOME_LOGIN) or a plugin that brings its own credentials
# (the agent service's agent_auth_provided) has already had its say.
#
# The core credential proxy (credential_proxy_serve) gets a route to Anthropic's API, which adds the
# claude-token CLAUDE_AUTH names, else your login (refreshed here); the container gets
# ANTHROPIC_BASE_URL pointed at it and CLAUDE_CODE_OAUTH_TOKEN set to the placeholder. And a route
# per MCP endpoint the "mcp" setting allows (a role's, per project group; none by default):
# claude.ai's MCP proxy for the connectors, and each remote MCP server of your Claude config, their
# OAuth tokens added on this machine. The run's config gets only those (CLAUDE_MCP_SERVERS,
# agent-init.sh), each pointed at its route. host/routes.py works them out.

# Anthropic's route on this loopback port in the container; the connectors' on the next, the
# servers' after.
CLAUDE_PROXY_PORT=47920
CLAUDE_PROXY_ARGS=(--port "$CLAUDE_PROXY_PORT" --dir "${CLAUDE_HOME_DIR:-$HOME/.claude}" --home "$HOME" --mcp "${CLAUDE_MCP:-}")
if [ -n "${CLAUDE_AUTH:-}" ]; then
  CLAUDE_PROXY_ARGS+=(--token "$CLAUDE_AUTH")
elif [ "${CLAUDE_HOME_LOGIN:-0}" = 1 ]; then
  CLAUDE_PROXY_ARGS+=(--login)
elif ! agent_auth_provided; then
  die "Claude Code needs credentials: pick a claude-token authentication (from 'claude setup-token') as the OAuth token of the claude agent, or switch its Mount ~/.claude on"
fi
CLAUDE_PROXY_JSON=$(python3 "$AGENT_DIR/host/routes.py" "${CLAUDE_PROXY_ARGS[@]}") || exit 1
CLAUDE_PROXY_ROUTES=$(jq -c '.routes' <<<"$CLAUDE_PROXY_JSON")
[ "$CLAUDE_PROXY_ROUTES" = '[]' ] || credential_proxy_serve claude "$CLAUDE_PROXY_ROUTES"
CLAUDE_MCP_SERVERS=$(jq -c '.mcpServers' <<<"$CLAUDE_PROXY_JSON")
[ "$CLAUDE_MCP_SERVERS" = '{}' ] || pass_value CLAUDE_MCP_SERVERS "$CLAUDE_MCP_SERVERS"

# The role's reasoning effort and model for the run's project group (the sandbox's AGENT_EFFORT and
# AGENT_MODEL), as launch.sh and chat.mjs read them: unset, medium and opus. An orchestrator's
# start_session effort reaches the chat bridge over its stdin instead, and wins.
case "${AGENT_EFFORT:-}" in
  ""|low|medium|high|xhigh|max) ;;
  *) die "The claude agent's reasoning effort must be one of: low, medium, high, xhigh, max (got: $AGENT_EFFORT)" ;;
esac
CLAUDE_EFFORT=${AGENT_EFFORT:-} CLAUDE_MODEL=${AGENT_MODEL:-}
pass_env CLAUDE_EFFORT CLAUDE_MODEL

# Environment variables of the profile's (SET-55), for agent-init.sh to put in Claude Code's
# settings: never one that carries its credentials, or their way (the proxy's), nor one the sandbox
# sets itself (agent-init.sh: no self-update, SEC-22; the host's claude.ai connectors alone).
if [ -n "${CLAUDE_ENV:-}" ]; then
  jq -e 'type == "object"' <<<"$CLAUDE_ENV" >/dev/null 2>&1 ||
    die "The claude agent's environment variables must be an object of names and values (got: $CLAUDE_ENV)"
  while IFS= read -r name; do
    [[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "The claude agent's environment variable '$name' is not a variable's name (letters, digits and _)"
    case "$name" in
      ANTHROPIC_BASE_URL|ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|CLAUDE_CODE_OAUTH_TOKEN)
        die "The claude agent's environment variable $name is the sandbox's own: Claude Code's credentials stay on this machine (pick its OAuth token in the profile)" ;;
      DISABLE_AUTOUPDATER|ENABLE_CLAUDEAI_MCP_SERVERS)
        die "The claude agent's environment variable $name is the sandbox's own: it sets it for every run" ;;
    esac
  done < <(jq -r 'keys[]' <<<"$CLAUDE_ENV")
  pass_value CLAUDE_ENV "$(jq -c 'map_values(tostring)' <<<"$CLAUDE_ENV")"
fi
