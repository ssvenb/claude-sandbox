# shellcheck shell=bash
# Host stage: Claude Code's credentials stay on this machine. Runs after the plugin host stage, so
# home.sh (your ~/.claude, CLAUDE_HOME_LOGIN) or a plugin that brings its own credentials
# (AGENT_AUTH_PROVIDED) has already had its say.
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
elif [ "${AGENT_AUTH_PROVIDED:-0}" != 1 ]; then
  die "Claude Code needs credentials: pick a claude-token authentication (from 'claude setup-token') as the OAuth token of the claude agent, or switch its Mount ~/.claude on"
fi
CLAUDE_PROXY_JSON=$(python3 "$AGENT_DIR/host/routes.py" "${CLAUDE_PROXY_ARGS[@]}") || exit 1
CLAUDE_PROXY_ROUTES=$(jq -c '.routes' <<<"$CLAUDE_PROXY_JSON")
[ "$CLAUDE_PROXY_ROUTES" = '[]' ] || credential_proxy_serve claude "$CLAUDE_PROXY_ROUTES"
CLAUDE_MCP_SERVERS=$(jq -c '.mcpServers' <<<"$CLAUDE_PROXY_JSON")
[ "$CLAUDE_MCP_SERVERS" = '{}' ] || pass_value CLAUDE_MCP_SERVERS "$CLAUDE_MCP_SERVERS"

# Effort level for the run; launch.sh defaults to "medium" when this is unset.
case "${CLAUDE_EFFORT:-}" in
  ""|low|medium|high|xhigh|max) pass_env CLAUDE_EFFORT ;;
  *) die "The claude agent's reasoning effort must be one of: low, medium, high, xhigh, max (got: $CLAUDE_EFFORT)" ;;
esac
pass_env CLAUDE_MODEL  # unset: Claude Code's own default model
