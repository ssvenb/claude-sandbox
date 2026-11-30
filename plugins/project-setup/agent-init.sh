# shellcheck shell=sh
# Agent stage: run the project's setup commands (`npm ci`, `make bootstrap`, `uv sync`, …) as the
# agent user, in /workspace — unprivileged, and in exactly the environment the agent itself will
# have, so a command that works here works when it repeats it.
# Priority 25: after git-workspace (20) has provisioned /workspace.

# Sourced, not executed, so nothing here may exit: a failure must leave the boot sequence intact.
if [ -n "${PROJECT_SETUP:-}" ] && cd /workspace; then
  # A half-provisioned workspace the agent knows about beats no agent at all, so a failed command
  # is reported and the boot continues. The loop reads a here-document, not a pipe, so it runs in
  # this shell and what it records outlives it; the commands read /dev/null, not the list.
  _ok="" _failed=""
  while IFS= read -r _cmd; do
    [ -n "$_cmd" ] || continue
    echo "🔧 project-setup: $_cmd"
    if sh -c "$_cmd" </dev/null; then
      _ok="$_ok${_ok:+; }\`$_cmd\`"
    else
      _rc=$?
      echo "⚠️  project-setup: setup command failed: $_cmd" >&2
      _failed="$_failed${_failed:+; }\`$_cmd\` (exit status $_rc)"
    fi
  done <<_PS_COMMANDS
$(printf '%s' "$PROJECT_SETUP" | jq -r '.[]')
_PS_COMMANDS

  # Tell the agent what boot already did, so it doesn't spend a turn re-running it, and what it
  # failed to do, so it doesn't take a missing dependency for a bug of the project's (#160).
  if [ -z "$_failed" ]; then
    _deps_list=$(printf '%s' "$PROJECT_SETUP" | jq -r 'map(select(. != "")) | join("; ")')
    printf 'Project setup commands were already run for you in /workspace during boot (%s); do not repeat them unless something is missing.\n' \
      "$_deps_list" >> "$AGENT_PROMPT_FILE"
  else
    {
      printf 'Project setup commands ran in /workspace during boot, but not all of them succeeded. '
      printf 'Failed, so what they install or build may be missing: %s. Find out why, fix it and rerun them.' "$_failed"
      [ -z "$_ok" ] || printf ' Succeeded, so do not repeat them unless something is missing: %s.' "$_ok"
      printf '\n'
    } >> "$AGENT_PROMPT_FILE"
  fi
  unset _cmd _rc _ok _failed _deps_list
fi
