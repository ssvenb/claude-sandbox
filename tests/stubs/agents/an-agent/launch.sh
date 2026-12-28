# shellcheck shell=sh
# Launch stage: the chat bridge for a web chat, else its program.
if [ "${AGENT_UI:-}" = chat ]; then
  exec "${SANDBOX_NODE:-node}" "$AGENT_DIR/chat.mjs"
fi
# shellcheck disable=SC2086
exec ${AGENT_LAUNCH_CMD:-an-agent} ${RESUME:+--resume="$RESUME"} "${AGENT_PROMPT:-}"
