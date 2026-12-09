# shellcheck shell=sh
# Agent stage (runs as 'node'). DeepSeek Harness approves every tool, path and command up front —
# the sandbox is the boundary, not the prompts — and sends no telemetry.
export DSH_PERMISSION_MODE=danger-full-access
export DSH_TELEMETRY_DISABLED=1
# dsh calls an MCP tool for at most 60 s, a limit an ACP session's servers cannot change (its MCP
# client's default, toolCallTimeoutMs, which its ACP mount leaves be): a plugin's long-poll tool
# answers within it (agent_mcp_server --timeout cannot raise it).
agent_mcp_tool_limit 60
