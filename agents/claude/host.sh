# shellcheck shell=bash
# Host stage: hand Claude Code its credentials. Runs after the plugin host stage, so home.sh (your
# ~/.claude) or a plugin that brings its own credentials has already set AGENT_AUTH_PROVIDED.

[ "${AGENT_AUTH_PROVIDED:-0}" = 1 ] \
  || : "${CLAUDE_CODE_OAUTH_TOKEN:?Claude Code needs credentials: pick a claude-token authentication (from 'claude setup-token') as the OAuth token of the claude agent, or switch its Mount ~/.claude on}"

pass_env CLAUDE_CODE_OAUTH_TOKEN

# Effort level for the run; launch.sh defaults to "medium" when this is unset.
case "${CLAUDE_EFFORT:-}" in
  ""|low|medium|high|xhigh|max) pass_env CLAUDE_EFFORT ;;
  *) die "The claude agent's reasoning effort must be one of: low, medium, high, xhigh, max (got: $CLAUDE_EFFORT)" ;;
esac
pass_env CLAUDE_MODEL  # unset: Claude Code's own default model
