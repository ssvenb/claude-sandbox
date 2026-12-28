# shellcheck shell=sh
# Launch stage: its program.
exec ${AGENT_LAUNCH_CMD:-another-agent} "${AGENT_PROMPT:-}"
