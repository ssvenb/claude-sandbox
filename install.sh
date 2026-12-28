#!/usr/bin/env bash
# Sets this checkout up to run sandboxes, for you and without root: checks what the host needs,
# creates the Python environment (uv), and installs every driver under drivers/ (but those skipped)
# as its driver.json declares: its install hook (setup.sh), its commands in ~/.local/bin, its flags;
# has the images fetched that belong to this archive (a clone of the repository builds them itself), brings
# its containers up (install-host.sh set them up), handing them the certificates you added to this machine
# (/usr/local/share/ca-certificates), and waits until each is ready. What the host needs machine-wide
# (packages, Docker, Sysbox, Docker's build cache) is install-host.sh's, run as root: this names what
# is missing and the command, and never runs it nor calls sudo.
#
#   ./install.sh [--yes] [--dev] [--skip DRIVER]... [--no-launchers] [--env NAME]... [DRIVER FLAGS]
#
#   --yes           install what is missing without asking: uv, into your home
#   --dev           also what the tests need: pytest, Playwright and its Chromium
#   --skip DRIVER   install nothing of the driver drivers/DRIVER (repeatable): no container of its;
#                   a command that an earlier run linked stays as it is
#   --no-launchers  link no command into ~/.local/bin
#   --env NAME      hand the sandbox the variable NAME as this environment has it (a proxy, what a route or a
#                   credential names); repeatable. Runs you start in a terminal take that terminal's environment
#
# None is remembered: give them again with each ./install.sh, which names those the last one had.
#
# Safe to run again: it only adds what is missing, and runs the drivers' hooks again.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# The drivers' manifests, and install.sh's arguments against the flags they declare: read before
# anything changes, with the system's python3 (no environment of the checkout's yet).
installer="$here/src/interfaces/driver/host/installer.py"

usage() {
  sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  local flags
  flags=$(python3 -I "$installer" help "$here" 2>/dev/null) && [ -n "$flags" ] && printf '\n%s\n' "$flags"
  exit "${1:-0}"
}
# What install-host.sh provides and install.sh cannot do without (INST-21): with no python3, named
# here, with whatever else of them is missing, before anything is read.
TOOLS="git jq curl docker python3"
missing_tools() { local cmd; for cmd in $TOOLS; do command -v "$cmd" >/dev/null 2>&1 || printf '%s ' "$cmd"; done; }
missing_said() {
  printf '❌ install.sh: Missing: %s. Have them installed as root, then run ./install.sh again:\n   run: sudo %s/install-host.sh --user %s\n' \
    "$1" "$here" "$(id -un)" >&2
  exit 1
}
command -v python3 >/dev/null 2>&1 || { gaps=$(missing_tools); missing_said "${gaps% }"; }
status=0
plan=$(python3 -I "$installer" args "$here" "$@") || status=$?
case $status in
  0) eval "$plan" ;;
  2) usage 1 >&2 ;;
  *) exit 1 ;;
esac
[ "$HELP" = 0 ] || usage
# An installation of the version before the services' stack is moved over by the migration script alone (MIG-03).
old_unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/claude-sandbox-sandbox.service"
if [ -e "$old_unit" ] || [ -L "$old_unit" ]; then
  printf '❌ install.sh: %s is there: an earlier version is installed, which is to be moved over first. Run: sudo %s/migrate-to-stack.py --user %s, then sudo %s/install-host.sh --user %s, then this again.\n' \
    "$old_unit" "$here" "$(id -un)" "$here" "$(id -un)" >&2
  exit 1
fi

say()  { printf '%s\n' "$*"; }
step() { printf '\n▸ %s\n' "$*"; }
ok()   { printf '  ✓ %s\n' "$*"; }
warn() { printf '⚠️  install.sh: %s\n' "$*" >&2; }
die()  { printf '❌ install.sh: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

# confirm <question>: yes with --yes; asks on a terminal; no otherwise.
confirm() {
  [ "$YES" = 1 ] && return 0
  [ -t 0 ] || return 1
  local answer
  read -r -p "  $1 [y/N] " answer
  case "$answer" in y|Y|yes|Yes) return 0 ;; *) return 1 ;; esac
}

# What install-host.sh provides, machine-wide and as root. This script never installs it nor runs
# install-host.sh: it names what is missing with the command that does (INST-21, INST-43).
host_hint="sudo $here/install-host.sh --user $(id -un)"
daemon_json=${DOCKER_DAEMON_JSON:-/etc/docker/daemon.json}
# Docker as the sandboxes reach it: through install-host.sh's broker where it is set up (#156).
host_info() { PYTHONPATH="$here/src" python3 -m orchestration.host.runtime 2>/dev/null; }  # the runtime port's runtime.info
sysbox_registered() { host_info | grep -q '"nested_containers": true'; }

# check_host: MISSING, what this cannot do without (INST-21); LACKING, what it can, worse, only said (INST-43).
check_host() {
  MISSING=() LACKING=()
  local cmd
  for cmd in $TOOLS; do have "$cmd" || MISSING+=("$cmd"); done
  [ "$(uname -s)" = Linux ] || return 0
  have sysbox-runc || LACKING+=(sysbox-runc)
  # The check image.py does for install-host.sh, read-only: empty when the cache is big enough.
  if [ -n "$(python3 -I "$here/src/orchestration/host/image.py" configure-cache "$daemon_json" 2>/dev/null)" ]; then
    LACKING+=("Docker's build cache")
  fi
}
why() {
  case "$1" in
    git) echo "a run started in a repo is one of that repo" ;;
    jq) echo "the plugins' host stages read their settings with it" ;;
    curl) echo "downloading uv when missing" ;;
    docker) echo "sandboxes are containers" ;;
    python3) echo "install.sh and the host services run on it" ;;
    sysbox-runc) echo "a sandbox with a Docker daemon of its own runs under it" ;;
    *) echo "below 40GB (in $daemon_json), nearly every session start rebuilds the image from scratch" ;;
  esac
}

step "Checking what the host needs"
[ "$(uname -s)" = Linux ] || warn "Only Linux hosts are tested; on $(uname -s) some plugins' host stages may not work."
check_host
for cmd in $TOOLS; do have "$cmd" && ok "$cmd"; done
for gap in ${MISSING[@]+"${MISSING[@]}"}; do warn "$gap is missing: $(why "$gap")."; done
for gap in ${LACKING[@]+"${LACKING[@]}"}; do warn "$gap is not set up: $(why "$gap")."; done
if have sysbox-runc && have docker && ! sysbox_registered; then
  warn "sysbox-runc is installed but this Docker daemon does not list it as a runtime: a sandbox with a Docker daemon of its own will refuse to start. Docker Desktop's daemon cannot use it; use Docker Engine on this host, or give no project's sandboxes one."
fi
if have docker && have python3 && ! host_info >/dev/null; then
  warn "docker is installed but its daemon does not answer: start it, and run $host_hint (it sets up claude-sandbox's Docker broker for you)."
fi
[ ${#MISSING[@]} = 0 ] || missing_said "${MISSING[*]}"
if [ ${#LACKING[@]} -gt 0 ]; then
  warn "To set up ${LACKING[*]}, run: $host_hint"
fi

step "Python environment (uv)"
if ! have uv; then
  # Its installer puts uv in ~/.local/bin, which may not be on this shell's PATH yet.
  export PATH="$HOME/.local/bin:$PATH"
fi
if ! have uv; then
  confirm "uv is missing. Install it with its official installer (https://astral.sh/uv/install.sh)?" \
    || die "uv is required: see https://docs.astral.sh/uv/getting-started/installation/"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  have uv || die "uv was installed but is not on the PATH: open a new shell and run ./install.sh again."
fi
ok "$(uv --version)"
if [ "$DEV" = 1 ]; then
  uv sync --project "$here" --frozen
  # Only the tests need it, so a failure (e.g. a missing system library) must not stop the install.
  uv run --project "$here" --no-sync playwright install chromium \
    || warn "Playwright's Chromium did not install: the browser tests will not run (see the error above)."
else
  # --inexact: a second run without --dev leaves the test tools of an earlier --dev in place.
  uv sync --project "$here" --frozen --no-dev --inexact
fi
ok "environment: $here/.venv"

# Every driver but those skipped, as its manifest declares: its install hook, its commands, in one place for all of
# them; then the stack, with what their flags say of it.
python3 -I "$installer" install "$here" "$@" || exit 1

step "Done"
say "  What a run is to go by is entered in the web UI: the authentications, a project group and a project of it, with a git URL as its repo;"
say "    then start a run of it with --project and that name (the commands above). ./run.sh --export and --import carry all of it to another machine."
