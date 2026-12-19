# shellcheck shell=sh
# The container side's warn and die (REQUIREMENTS.md › Logging, LOG-39, LOG-40): what every container
# shell script warns and dies with, from $SANDBOX_LIB/common/container/output.sh. Loaded by the
# plugin and agent interfaces' container libraries (plugins.sh, agents.sh) before a line of their
# own, so that each stage script has them; a script that runs on its own loads it from
# ${SANDBOX_LIB:-/usr/local/lib/sandbox}. POSIX sh; sourcing it defines two functions and nothing else.
#
#   warn "COMPONENT: MESSAGE"   `⚠️  COMPONENT: MESSAGE` on standard error, and the script goes on
#   die "COMPONENT: MESSAGE"    `❌ COMPONENT: MESSAGE` on standard error, and exit status 1: in a
#                               stage script, sourced by the boot, that ends the container's boot (LOG-44)
#
# COMPONENT is the plugin's, the agent's or the script's name, as the user knows it.

warn() { printf '⚠️  %s\n' "$*" >&2; }
die() { printf '❌ %s\n' "$*" >&2; exit 1; }
