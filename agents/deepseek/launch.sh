# shellcheck shell=sh
# Launch stage (runs as 'node', last thing the boot sequence does). DeepSeek Harness has no terminal
# interface, so it runs only as a web chat (run.sh --chat): behind its chat bridge, which starts
# `dsh --profile acp` and drives it over the Agent Client Protocol, on the sandbox's own Node.
#
# The briefing goes into ~/.agents/AGENTS.md, the user-global instructions dsh puts into its system
# prompt, so it costs no turn and is context rather than a task.
if [ "${AGENT_UI:-}" != chat ]; then
  echo "❌ deepseek: DeepSeek Harness has no terminal interface; start it as a web chat (the web UI, or run.sh --chat)." >&2
  exit 1
fi
mkdir -p "$HOME/.agents"
printf '%s\n' "${AGENT_PROMPT:-}" >"$HOME/.agents/AGENTS.md"
exec "${SANDBOX_NODE:-node}" "$AGENT_DIR/chat.mjs"
