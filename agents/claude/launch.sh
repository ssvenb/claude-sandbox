# shellcheck shell=sh
# Launch stage (runs as 'node', last thing the boot sequence does). $AGENT_LAUNCH_CMD may have
# been replaced by a plugin with a wrapper; unquoted on purpose so it
# splits into words. The effort level
# defaults to medium. The briefing goes into the system prompt rather than a first
# message, so it costs no turn, stays out of the transcript and survives /clear.
#
# Every run's conversation gets an id derived from its RUN_ID, so `run.sh --resume` picks the
# same conversation back up. Every sandbox works in /workspace, so all their transcripts share one
# project directory and `--continue` would grab whichever run was last, not this one. The
# transcript only outlives the container when ~/.claude is mounted (CLAUDE_HOME_MOUNT); without it a
# resumed run starts a fresh conversation under the same id.
#
# $AGENT_TASK (run.sh --task) is the conversation's first message: the agent starts on it at once.
# A web chat (run.sh --chat) has no terminal: the agent runs behind its chat bridge, which drives
# it through the Claude Agent SDK and resumes the same conversation, on the sandbox's own Node.
#
# The MCP servers plugins gave it (the agent service's $AGENT_MCP_SERVERS) join its config's, for
# the TUI; the chat bridge hands them the SDK as well.
if [ -n "${AGENT_MCP_SERVERS:-}" ]; then
  [ -f "$HOME/.claude.json" ] || echo '{}' >"$HOME/.claude.json"
  mcp_tmp=$(mktemp)
  jq --argjson added "$AGENT_MCP_SERVERS" \
    '.mcpServers = ((.mcpServers // {}) + ($added | map_values({type: "stdio", command, args})))' \
    "$HOME/.claude.json" >"$mcp_tmp" && mv -f "$mcp_tmp" "$HOME/.claude.json"
  unset mcp_tmp
fi
if [ "${AGENT_UI:-}" = chat ]; then
  exec "${SANDBOX_NODE:-node}" "$AGENT_DIR/chat.mjs"
fi
session="5a4db0c0-0000-4000-8000-000000${RUN_ID:?}"
if [ "${RESUME:-0}" = 1 ] && [ -f "$HOME/.claude/projects/-workspace/$session.jsonl" ]; then
  set -- --resume "$session"
else
  set -- --session-id "$session"
fi
# shellcheck disable=SC2086
${AGENT_LAUNCH_CMD:-claude} --dangerously-skip-permissions "$@" \
  --effort "${CLAUDE_EFFORT:-medium}" --model "${CLAUDE_MODEL:-opus}" ${AGENT_PROMPT:+--append-system-prompt "$AGENT_PROMPT"} \
  ${AGENT_TASK:+"$AGENT_TASK"}
