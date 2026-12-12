# shellcheck shell=sh
# Agent stage (runs as 'node'). Seeds Claude Code's config so it boots non-interactively: skip
# onboarding, accept the --dangerously-skip-permissions warning, and trust /workspace. Its MCP
# servers are the Playwright one, on the image's headless Chromium, so the agent has browser tools,
# and those the host allowed (CLAUDE_MCP_SERVERS, agent.py: the remote ones pointed at the host's
# credential proxy), and no others.

# The global npm prefix is root-owned, so the auto-updater could not write there anyway; the
# version is pinned at image build time.
export DISABLE_AUTOUPDATER=1
# claude.ai connectors come from the host, those allowed alone, among the servers below: Claude Code
# does not look for any itself (the placeholder token could not list them anyway).
export ENABLE_CLAUDEAI_MCP_SERVERS=false

CONFIG="$HOME/.claude.json"
[ -f "$CONFIG" ] || echo '{}' > "$CONFIG"
mcp=${CLAUDE_MCP_SERVERS:-}
[ -n "$mcp" ] || mcp='{}'
tmp=$(mktemp)
jq --argjson allowed "$mcp" '.hasCompletedOnboarding = true
    | .theme = (.theme // "dark")
    | .bypassPermissionsModeAccepted = true
    | .skipDangerousModePermissionPrompt = true
    | .projects["/workspace"].hasTrustDialogAccepted = true
    | .mcpServers = ({playwright: {type: "stdio", command: "playwright-mcp",
        args: ["--headless", "--isolated", "--no-sandbox", "--executable-path", "/usr/bin/chromium"]}} + $allowed)' \
   "$CONFIG" > "$tmp" && mv -f "$tmp" "$CONFIG"
unset CONFIG tmp mcp

# The profile's environment variables (CLAUDE_ENV, agent.py: checked there), as Claude Code's own
# settings carry them: over those of the copied ~/.claude/settings.json.
if [ -n "${CLAUDE_ENV:-}" ]; then
  settings="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json"
  mkdir -p "${settings%/*}"
  [ -s "$settings" ] || echo '{}' > "$settings"
  tmp=$(mktemp)
  jq --argjson env "$CLAUDE_ENV" '.env = ((.env // {}) + $env)' "$settings" > "$tmp" && mv -f "$tmp" "$settings"
  unset settings tmp
fi
