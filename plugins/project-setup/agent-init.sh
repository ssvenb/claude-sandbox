# shellcheck shell=sh
# Agent stage: run the project's setup commands (`npm ci`, `make bootstrap`, `uv sync`, …) as the
# agent user, in /workspace — unprivileged, with the secrets already dropped, and in exactly the
# environment the agent itself will have, so a command that works here works when it repeats it.
# Priority 25: after the workspace plugins (20), before the guardrails (30) and the launcher (40).

# Sourced, not executed, so nothing here may exit: a failure must leave the boot sequence intact.
if [ -n "${PROJECT_SETUP:-}" ] && cd /workspace; then
  # A half-provisioned workspace the agent knows about beats no agent at all, so a failed command
  # is reported and the boot continues.
  printf '%s' "$PROJECT_SETUP" | jq -r '.[]' | while IFS= read -r _cmd; do
    [ -n "$_cmd" ] || continue
    echo "🔧 project-setup: $_cmd"
    sh -c "$_cmd" || echo "⚠️  project-setup: setup command failed: $_cmd" >&2
  done

  # Tell the agent what boot already did, so it doesn't spend a turn re-running it.
  _deps_list=$(printf '%s' "$PROJECT_SETUP" | jq -r 'map(select(. != "")) | join("; ")')
  printf 'Project setup commands were already run for you in /workspace during boot (%s); do not repeat them unless something is missing.\n' \
    "$_deps_list" >> "$AGENT_PROMPT_FILE"
  unset _cmd _deps_list
fi
