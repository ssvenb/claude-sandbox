#!/usr/bin/env bash
# Sets this checkout up to run sandboxes and their web UI, for you and without root: checks what the
# host needs, creates the Python environment (uv), builds the web UI (npm) and puts two commands on
# your PATH. What the host needs machine-wide (packages, Docker, Sysbox, Docker's build cache) is
# install-host.sh's, run as root: this names what is missing and the command, and never calls sudo
# but to offer that command where sudo works without a password.
#
#   ./install.sh [--yes] [--dev] [--no-web] [--no-launchers] [--group NAME [--project DIR]...] [--bind HOST]
#
#   --yes           install what is missing without asking: uv and Node into your home; where sudo
#                   works without a password, the host's part first (sudo ./install-host.sh --user you)
#   --dev           also what the tests need: pytest, Playwright and its Chromium
#   --no-web        skip the web UI (no Node needed): run.sh alone
#   --no-launchers  do not link `claude-sandbox` and `claude-sandbox-web` into ~/.local/bin
#   --group NAME    the project group the --project ones are of, added to this machine's groups if new
#   --project DIR   configure DIR's git repo (its origin) as a project of that group
#                   (~/.config/claude-sandbox/projects/<its name>.json); repeatable, needs --group
#   --bind HOST     the systemd service listens on HOST (a name or address, e.g. a VPN's) instead of
#                   loopback; later runs without it keep it. There is no login (it passes --insecure-no-login):
#                   bind only a private network, or use drivers/web/serve-oauth.sh instead
#
# Safe to run again: it only adds what is missing, and rebuilds the web UI.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
YES=0 DEV=0 WEB=1 LAUNCHERS=1 PROJECTS=() GROUP="" BIND=""
NODE_MIN=20.19  # what the web UI's build (Vite) needs: web/package.json's engines

usage() { sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
while [ $# -gt 0 ]; do
  case "$1" in
    -y|--yes) YES=1 ;;
    --dev) DEV=1 ;;
    --no-web) WEB=0 ;;
    --no-launchers) LAUNCHERS=0 ;;
    --project) [ $# -ge 2 ] || { echo "--project needs a directory." >&2; usage 1 >&2; }
      PROJECTS+=("$2"); shift ;;
    --group) [ $# -ge 2 ] || { echo "--group needs a project group's name." >&2; usage 1 >&2; }
      GROUP=$2; shift ;;
    --bind) [ $# -ge 2 ] || { echo "--bind needs a host." >&2; usage 1 >&2; }
      BIND=$2; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown argument: $1" >&2; usage 1 >&2 ;;
  esac
  shift
done
# A project is of a group (CFG-19): said before anything changes.
if [ ${#PROJECTS[@]} -gt 0 ] && [ -z "$GROUP" ]; then
  echo "❌ --project needs --group NAME: the project group the projects are of." >&2; exit 1
fi
[ -z "$GROUP" ] || [[ "$GROUP" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] ||
  { echo "❌ --group $GROUP: a group's name is letters, digits, '_', '-' and '.'." >&2; exit 1; }

say()  { printf '%s\n' "$*"; }
step() { printf '\n▸ %s\n' "$*"; }
ok()   { printf '  ✓ %s\n' "$*"; }
warn() { printf '  ⚠️  %s\n' "$*" >&2; }
die()  { printf '❌ %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

# confirm <question>: yes with --yes; asks on a terminal; no otherwise.
confirm() {
  [ "$YES" = 1 ] && return 0
  [ -t 0 ] || return 1
  local answer
  read -r -p "  $1 [y/N] " answer
  case "$answer" in y|Y|yes|Yes) return 0 ;; *) return 1 ;; esac
}

# What install-host.sh provides, machine-wide and as root. This script never installs it itself: it
# names what is missing with the command that does. With sudo that works without asking (a personal
# machine), it offers to run that command first, and with --yes runs it.
host_cmd=("$here/install-host.sh" --user "$(id -un)")
host_hint="sudo ${host_cmd[*]}"
daemon_json=${DOCKER_DAEMON_JSON:-/etc/docker/daemon.json}
# Docker as the sandboxes reach it: through install-host.sh's broker where it is set up (#156).
host_info() { python3 "$here/src/orchestration/host/sandbox_docker.py" host.info 2>/dev/null; }
sysbox_registered() { host_info | grep -q '"sysbox-runc"'; }

# check_host [quiet]: MISSING, what this cannot do without; LACKING, what it can, worse.
check_host() {
  MISSING=() LACKING=()
  local cmd
  for cmd in git jq curl docker; do have "$cmd" || MISSING+=("$cmd"); done
  [ "$(uname -s)" = Linux ] || return 0
  have sysbox-runc || LACKING+=(sysbox-runc)
  # The check image.py does for install-host.sh, read-only: empty when the cache is big enough.
  if have python3 && [ -n "$(python3 -I "$here/src/orchestration/host/image.py" configure-cache "$daemon_json" 2>/dev/null)" ]; then
    LACKING+=("Docker's build cache")
  fi
}
why() {
  case "$1" in
    git) echo "git-workspace reads the repo you launch from" ;;
    jq) echo "the plugins' host stages read their settings with it" ;;
    curl) echo "downloading uv and Node when they are missing" ;;
    docker) echo "sandboxes are containers" ;;
    sysbox-runc) echo "the permissions plugin's docker option runs sandboxes under it" ;;
    *) echo "below 40GB (in $daemon_json), nearly every session start rebuilds the image from scratch" ;;
  esac
}

step "Checking what the host needs"
[ "$(uname -s)" = Linux ] || warn "Only Linux hosts are tested; on $(uname -s) some plugins' host stages may not work."
check_host
if [ "$(uname -s)" = Linux ] && [ $((${#MISSING[@]} + ${#LACKING[@]})) -gt 0 ]; then
  gaps=$(printf '%s, ' ${MISSING[@]+"${MISSING[@]}"} ${LACKING[@]+"${LACKING[@]}"}); gaps=${gaps%, }
  if [ "$(id -u)" = 0 ]; then run_host=("${host_cmd[@]}")
  elif have sudo && sudo -n true 2>/dev/null; then run_host=(sudo "${host_cmd[@]}")
  else run_host=()
  fi
  if [ ${#run_host[@]} -gt 0 ] && confirm "The host lacks $gaps. Set it up with: $host_hint ?"; then
    "${run_host[@]}" || die "install-host.sh failed: see the error above."
    check_host
  fi
fi
for cmd in git jq curl docker; do have "$cmd" && ok "$cmd"; done
for gap in ${MISSING[@]+"${MISSING[@]}"}; do warn "$gap is missing: $(why "$gap")."; done
for gap in ${LACKING[@]+"${LACKING[@]}"}; do warn "$gap is not set up: $(why "$gap")."; done
if have sysbox-runc && have docker && ! sysbox_registered; then
  warn "sysbox-runc is installed but this Docker daemon does not list it as a runtime: the permissions plugin's docker option will refuse to start. Docker Desktop's daemon cannot use it; use Docker Engine on this host, or switch the permissions plugin's docker option off in your projects."
fi
if have docker && have python3 && ! host_info >/dev/null; then
  warn "docker is installed but its daemon does not answer: start it, and run $host_hint (it sets up claude-sandbox's Docker broker for you)."
fi
have flock || warn "flock (util-linux) is missing: the credential proxy (upstream-proxy, the claude agent) needs it."
if [ ${#MISSING[@]} -gt 0 ]; then
  if [ "$(uname -s)" = Linux ]; then
    die "Missing: ${MISSING[*]}. Have them installed as root, then run ./install.sh again:
   run: $host_hint"
  fi
  die "Missing: ${MISSING[*]}. Install them and run ./install.sh again."
fi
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
  # Only the tests need it, so a failure (e.g. a missing system library) must not stop the web UI's build.
  uv run --project "$here" --no-sync playwright install chromium \
    || warn "Playwright's Chromium did not install: the browser tests will not run (see the error above)."
else
  # --inexact: a second run without --dev leaves the test tools of an earlier --dev in place.
  uv sync --project "$here" --frozen --no-dev --inexact
fi
ok "environment: $here/.venv"

if [ "$WEB" = 1 ]; then
  step "Web UI (React, built with npm)"
  if ! have node && [ -n "${SHELL:-}" ]; then
    # Run from a service or cron, PATH lacks what the user's shell rc adds (nvm, fnm, volta): take that PATH.
    rc_path=$("$SHELL" -ic 'printf "\n%s" "$PATH"' </dev/null 2>/dev/null | tail -n1) && [ -n "$rc_path" ] && export PATH="$rc_path"
  fi
  node_ok=0
  have node && node_ok=$(node -p "const [a, b] = process.versions.node.split('.').map(Number), [x, y] = '$NODE_MIN'.split('.').map(Number); a > x || (a === x && b >= y) ? 1 : 0" 2>/dev/null || echo 0)
  if { ! have npm || [ "$node_ok" != 1 ]; } \
    && confirm "Node $NODE_MIN+ with npm is missing. Install the current Node 22 from nodejs.org into ~/.local/node?"; then
    os=$(uname -s | tr '[:upper:]' '[:lower:]') arch=$(uname -m)
    case "$arch" in x86_64) arch=x64 ;; aarch64) arch=arm64 ;; esac
    dist=https://nodejs.org/dist/latest-v22.x
    tarball=$(curl -fsSL "$dist/SHASUMS256.txt" | awk -v end="-$os-$arch.tar.gz" '$2 ~ end"$" {print $2}')
    [ -n "$tarball" ] || die "nodejs.org has no Node 22 for $os-$arch: install Node $NODE_MIN+ yourself."
    rm -rf "$HOME/.local/node" && mkdir -p "$HOME/.local/node" "$HOME/.local/bin"
    curl -fsSL "$dist/$tarball" | tar -xz --strip-components=1 -C "$HOME/.local/node"
    ln -sfn "$HOME/.local/node/bin/node" "$HOME/.local/node/bin/npm" "$HOME/.local/node/bin/npx" "$HOME/.local/bin/"
    export PATH="$HOME/.local/bin:$PATH"
    have node && node_ok=1
  fi
  if ! have npm || [ "$node_ok" != 1 ]; then
    if have node; then found="node $(node --version) is too old"; else found="node is missing"; fi
    # Distribution packages are often older than that, so say where a current one comes from.
    die "$found: building the web UI needs Node $NODE_MIN or later, with npm.
   Install it (https://nodejs.org/en/download, or your package manager's nodejs + npm if recent enough)
   and run ./install.sh again — or pass --no-web to set up run.sh alone."
  fi
  ok "node $(node --version), npm $(npm --version)"
  (cd "$here/web" && npm ci --no-audit --no-fund && npm run build)
  ok "built: $here/web/dist"

fi

if [ -n "$GROUP" ]; then
  step "Projects"
  config="$HOME/.config/claude-sandbox"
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
    jq -n --arg group "$GROUP" --arg repo "$url" '{group: $group, plugins: {"git-workspace": {repo: $repo}}}' >"$file"
  done
  ok "group $GROUP; $listing ($(find "$listing" -maxdepth 1 -name '[!.]*.json' | wc -l) configured)"
fi

if [ "$LAUNCHERS" = 1 ]; then
  step "Commands"
  bin="$HOME/.local/bin"
  mkdir -p "$bin"
  ln -sfn "$here/run.sh" "$bin/claude-sandbox"
  ok "claude-sandbox      → $here/run.sh"
  if [ "$WEB" = 1 ]; then
    ln -sfn "$here/drivers/web/serve.sh" "$bin/claude-sandbox-web"
    ok "claude-sandbox-web  → $here/drivers/web/serve.sh"
  fi
  case ":$PATH:" in *":$bin:"*) ;; *) warn "$bin is not on your PATH: add it (export PATH=\"\$HOME/.local/bin:\$PATH\") to use them." ;; esac
fi

if [ "$WEB" = 1 ] && have systemctl; then
  step "Service (systemd)"
  service=claude-sandbox-web.service
  units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  start="ExecStart=$here/drivers/web/serve.sh"
  if [ -f "$units/$service" ] && ! grep -qxF "$start" "$units/$service"; then
    # One running another checkout's server: pointed at this one.
    sed -i "s|^ExecStart=.*|$start|" "$units/$service"
    systemctl --user daemon-reload
    ok "$service (now runs $here/drivers/web/serve.sh)"
  elif systemctl cat "$service" >/dev/null 2>&1 || systemctl --user cat "$service" >/dev/null 2>&1; then
    ok "$service (already registered)"
  elif systemctl --user show-environment >/dev/null 2>&1; then
    mkdir -p "$units"
    # PATH as this shell has it: the server runs docker, uv, git and jq.
    cat >"$units/$service" <<UNIT
[Unit]
Description=claude-sandbox web UI
After=network-online.target

[Service]
$start
Environment="PATH=$PATH"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
    systemctl --user daemon-reload
    systemctl --user enable --now "$service"
    ok "$service (user service; loginctl enable-linger keeps it running while you are logged out)"
  else
    warn "no systemd user session: $service not registered."
  fi
  if [ -n "$BIND" ] && [ -f "$units/$service" ]; then
    # A drop-in, not the unit's ExecStart: the check above rewrites an ExecStart that has arguments.
    # --bind is the choice to go without a login here: main.py refuses it alone off loopback.
    dropin=$(printf '[Service]\nExecStart=\n%s --bind %s --insecure-no-login' "$start" "$BIND")
    # Restart only on a change: the dashboard's sync runs this inside the service, and restarts it itself.
    if [ "$(cat "$units/$service.d/bind.conf" 2>/dev/null)" != "$dropin" ]; then
      mkdir -p "$units/$service.d"
      printf '%s\n' "$dropin" >"$units/$service.d/bind.conf"
      systemctl --user daemon-reload
      systemctl --user restart "$service"
    fi
    ok "$service listens on $BIND ($units/$service.d/bind.conf)"
  fi
fi

# The orchestrator service: one per user, serving the delegation contract to every orchestrator run
# (the orchestrator plugin's host stage asks it for the run's socket). Registered like the web UI's.
if have systemctl; then
  step "Orchestrator service (systemd)"
  oservice=claude-sandbox-orchestrator.service
  ounits="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  ostart="ExecStart=$here/drivers/orchestrator/serve.sh"
  if systemctl cat "$oservice" >/dev/null 2>&1; then
    # install-host.sh --checkout's. A user unit beside it would want the one socket: the second to
    # start would fail, and restart, forever.
    if [ -f "$ounits/$oservice" ]; then
      systemctl --user disable --now "$oservice" >/dev/null 2>&1 || true
      rm -f "$ounits/$oservice"
      systemctl --user daemon-reload >/dev/null 2>&1 || true
      warn "$oservice: a user unit beside the system one, disabled and removed ($ounits/$oservice)"
    fi
    ok "$oservice (system service)"
  elif [ -f "$ounits/$oservice" ] && ! grep -qxF "$ostart" "$ounits/$oservice"; then
    sed -i "s|^ExecStart=.*|$ostart|" "$ounits/$oservice"
    systemctl --user daemon-reload
    systemctl --user restart "$oservice" || true
    ok "$oservice (now runs $here/drivers/orchestrator/serve.sh)"
  elif systemctl --user cat "$oservice" >/dev/null 2>&1; then
    ok "$oservice (already registered)"
  elif systemctl --user show-environment >/dev/null 2>&1; then
    mkdir -p "$ounits"
    # PATH as this shell has it: the sessions it starts run docker, uv, git and jq.
    cat >"$ounits/$oservice" <<UNIT
[Unit]
Description=claude-sandbox orchestrator service (the delegation contract for orchestrator runs)

[Service]
$ostart
Environment="PATH=$PATH"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
    systemctl --user daemon-reload
    systemctl --user enable --now "$oservice"
    ok "$oservice (user service)"
  elif [ -d "${SYSTEMD_RUNTIME_DIR:-/run/systemd/system}" ]; then
    # systemd runs, but not for this user (a web UI that is a system service, say): an error, not a
    # warning the dashboard's update would pass over, as every orchestrator run would fail.
    die "no systemd user session to register $oservice with: run: sudo $(printf '%q ' "${host_cmd[@]}")--checkout $(printf '%q' "$here")"
  else
    warn "no systemd running: $oservice not registered; start $here/drivers/orchestrator/serve.sh yourself for orchestrator runs."
  fi
fi

step "Done"
say "  A project is a file in ~/.config/claude-sandbox/projects, its name the file's, of a project group of ~/.config/claude-sandbox/settings.json:"
say "    echo '{\"group\": \"work\", \"plugins\": {\"git-workspace\": {\"repo\": \"https://github.com/owner/repo\"}}}' > ~/.config/claude-sandbox/projects/my-app.json"
say "    # git-workspace's \"repo\": a git URL; the web UI's gear edits its settings"
say "    claude-sandbox --project my-app # or $here/run.sh --project my-app"
if [ "$WEB" = 1 ]; then
  say "  The web UI, for every project in ~/.config/claude-sandbox/projects:"
  say "    claude-sandbox-web              # http://127.0.0.1:8787"
  [ -z "$BIND" ] || say "  The service: http://$BIND:8787"
fi
