# shellcheck shell=sh
# Agent stage: start the project's server, and give the agent its tools for it (bin/mcp-server:
# status, restart, log, …), which say what the server is, so the briefing need not.
# Priority 28: after project-setup (25) installed what the server needs.

[ -n "${DEV_SERVER_COMMAND:-}" ] || return 0

# Sourced, so nothing here may exit: a server that will not start leaves the boot intact.
"$PLUGIN_DIR/bin/sandbox-server" start || echo "⚠️  dev-server: could not start: $DEV_SERVER_COMMAND" >&2

agent_mcp_server dev-server python3 -I "$PLUGIN_DIR/bin/mcp-server"
