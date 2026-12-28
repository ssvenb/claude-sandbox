# shellcheck shell=sh
# Agent stage: its briefing.
[ -z "${A_PLUGIN_COMMAND:-}" ] || agent_briefing_is_open || return 0
[ -z "${A_PLUGIN_COMMAND:-}" ] || printf 'a-plugin runs `%s`.\n' "$A_PLUGIN_COMMAND" | agent_brief
