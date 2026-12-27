#!/usr/bin/env bash
# Sets this checkout up to run sandboxes, for you and without root: checks what the host needs,
# creates the Python environment (uv), and installs every driver under drivers/ (but those skipped)
# as its driver.json declares: its install hook (setup.sh), its commands in ~/.local/bin, its systemd
# units; builds the image of the sandbox's services from this checkout and brings them up in containers
# (install-host.sh set them up), and waits until each answers. What the host needs machine-wide
# (packages, Docker, Sysbox, Docker's build cache) is install-host.sh's, run as root: this names what
# is missing and the command, and never runs it nor calls sudo.
#
#   ./install.sh [--yes] [--dev] [--skip DRIVER]... [--no-launchers] [--group NAME [--project DIR]...] [DRIVER FLAGS]
#
#   --yes           install what is missing without asking: uv (and what a driver's hook installs,
#                   such as Node) into your home
#   --dev           also what the tests need: pytest, Playwright and its Chromium
#   --skip DRIVER   install nothing of the driver drivers/DRIVER (repeatable); what an earlier run
#                   installed of it stays as it is
#   --no-launchers  link no command into ~/.local/bin
#   --group NAME    the project group the --project ones are of, added to this machine's groups if new
#   --project DIR   configure DIR's git repo (its origin) as a project of that group
#                   (~/.config/claude-sandbox/projects/<its name>.json); repeatable, needs --group
#
# Safe to run again: it only adds what is missing, and runs the drivers' hooks again.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# The drivers' manifests, and install.sh's arguments against the flags they declare: read before
# anything changes, with the system's python3 (no environment of the checkout's yet).
installer="$here/src/interfaces/driver/host/installer.py"

usage() {
  sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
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
# A project is of a group (CFG-19): said before anything changes.
if [ ${#PROJECTS[@]} -gt 0 ] && [ -z "$GROUP" ]; then
  echo "❌ install.sh: --project needs --group NAME: the project group the projects are of." >&2; exit 1
fi
[ -z "$GROUP" ] || [[ "$GROUP" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] ||
  { echo "❌ install.sh: --group $GROUP: a group's name is letters, digits, '_', '-' and '.'." >&2; exit 1; }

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
    git) echo "git-workspace reads the repo you launch from" ;;
    jq) echo "the plugins' host stages read their settings with it" ;;
    curl) echo "downloading uv (and what a driver's install hook downloads) when missing" ;;
    docker) echo "sandboxes are containers" ;;
    python3) echo "install.sh and the host services run on it" ;;
    sysbox-runc) echo "the virtualization plugin's docker option runs sandboxes under it" ;;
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
  warn "sysbox-runc is installed but this Docker daemon does not list it as a runtime: the virtualization plugin's docker option will refuse to start. Docker Desktop's daemon cannot use it; use Docker Engine on this host, or switch the virtualization plugin's docker option off in your projects."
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

if [ -n "$GROUP" ]; then
  step "Projects"
  config="${SANDBOX_SETTINGS_DIR:-$HOME/.config/claude-sandbox}"  # the settings directory (SET-31)
  listing="$config/projects"
  mkdir -p "$listing"
  # The group, among this machine's (its settings' "groups"), once.
  settings="$config/settings.json"
  [ -s "$settings" ] || echo '{}' >"$settings"
  jq --arg g "$GROUP" 'if (.groups // []) | index($g) then . else .groups = ((.groups // []) + [$g]) end' "$settings" >"$settings.tmp" &&
    mv -f "$settings.tmp" "$settings"
  for project in ${PROJECTS[@]+"${PROJECTS[@]}"}; do
    [ -d "$project" ] || die "--project $project: no such directory."
    project=$(cd "$project" && pwd)
    file="$listing/$(basename "$project").json"
    [ -e "$file" ] && continue
    # A project's repo is a git URL, cloned in the container alone: the checkout's origin.
    url=$(git -C "$project" remote get-url origin 2>/dev/null) || die "--project $project: no git checkout with an 'origin' remote."
    jq -n --arg group "$GROUP" --arg repo "$url" '{group: $group, repo: $repo}' >"$file"
  done
  ok "group $GROUP; $listing ($(find "$listing" -maxdepth 1 -name '[!.]*.json' | wc -l) configured)"
fi

# The host services' environment (INST-88, INST-89, INST-93): written anew from this one on every
# run, readable by you alone, before any driver's service starts and reads it. Renamed into place:
# whatever was there (a link among them) is replaced, never written through.
step "The host services' environment"
# A line break in a value would add a line of its own to the file, PATH among them (INST-140).
for name in PATH SANDBOX_SETTINGS_DIR CLAUDE_SANDBOX_SERVICES; do
  case "${!name-}" in *$'\n'*|*$'\r'*) die "$name contains a line break: the host services' environment cannot hold it." ;; esac
done
envdir="$HOME/.config/claude-sandbox"
mkdir -p "$envdir"
envtmp=$(mktemp "$envdir/.environment.XXXXXX")
chmod 600 "$envtmp"
{
  printf 'PATH=%s\n' "$PATH"
  if [ -n "${SANDBOX_SETTINGS_DIR+x}" ]; then printf 'SANDBOX_SETTINGS_DIR=%s\n' "$SANDBOX_SETTINGS_DIR"; fi
  if [ -n "${CLAUDE_SANDBOX_SERVICES+x}" ]; then printf 'CLAUDE_SANDBOX_SERVICES=%s\n' "$CLAUDE_SANDBOX_SERVICES"; fi
  # Debug lines in the host services' diagnostics (LOG-12): `debug` alone turns them on.
  if [ "${CLAUDE_SANDBOX_LOG-}" = debug ]; then printf 'CLAUDE_SANDBOX_LOG=debug\n'; fi
} >"$envtmp"
mv -f "$envtmp" "$envdir/environment"
ok "$envdir/environment"

# Every driver but those skipped, as its manifest declares: its install hook, its commands, its
# systemd units, in one place for all of them.
python3 -I "$installer" install "$here" "$@" || exit 1

step "Done"
say "  A project is a file in ~/.config/claude-sandbox/projects, its name the file's, of a project group of ~/.config/claude-sandbox/settings.json:"
say "    echo '{\"group\": \"work\", \"repo\": \"https://github.com/owner/repo\", \"plugins\": {\"git-workspace\": {\"enabled\": true}}}' > ~/.config/claude-sandbox/projects/my-app.json"
say "    # its \"repo\": a git URL, which git-workspace (switched on) clones; then start a run of it with --project my-app (the commands above)"
