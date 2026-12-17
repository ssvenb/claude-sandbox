#!/usr/bin/env bash
# The machine-wide setup that ./install.sh needs, for the user who will run it: root only.
#
#   sudo ./install-host.sh --user NAME [--checkout DIR] [--remove-from-docker-group] [--sysbox-version VERSION [--sysbox-sha256 HASH]]
#
#   --user NAME           who runs the sandboxes: through Docker's broker, set up for them
#   --checkout DIR        NAME's checkout: the units the drivers' manifests (this copy's drivers/*/driver.json)
#                         mark `system`, as system units of DIR run as NAME, for a NAME without a
#                         systemd user session (a web UI that is a system service), and a polkit rule
#                         letting NAME restart them (the web UI's Update and restart)
#   --remove-from-docker-group  take NAME out of the docker group (root on this host): the broker does without it
#   --sysbox-version V    install Sysbox V (e.g. 0.7.1), not its latest, in place of another; fails if it does not
#                         (running containers leave Sysbox as it is, and that is said)
#   --sysbox-sha256 HASH  the .deb's sha256: refused when it differs (needs --sysbox-version)
#
# It installs git, jq, curl and python3 with the system's package manager, Docker Engine with
# Docker's script (https://get.docker.com), Sysbox (.deb hosts) from its GitHub releases, gives
# Docker's build cache 40GB (/etc/docker/daemon.json), and sets up claude-sandbox's Docker broker
# (src/broker/broker.py and sandbox_api.py, copied to a root-owned directory, on a systemd socket only NAME may open):
# NAME runs sandboxes through it rather than the docker group. It restarts Docker only right after
# finding no container running: with some, Sysbox and the build cache are left as they are, and said.
# A daemon.json that is no JSON object stops it, unchanged. It touches no home directory and needs
# nothing from ./install.sh (no venv), so root can run it from a copy it owns rather than from the
# service user's checkout. Safe to run again: a second run with the same arguments changes nothing.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
USER_NAME="" CHECKOUT="" SYSBOX_VERSION="" SYSBOX_SHA256="" REMOVE_FROM_DOCKER_GROUP=0

usage() { sed -n '2,24p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
while [ $# -gt 0 ]; do
  case "$1" in
    --user) [ $# -ge 2 ] || { echo "--user needs a name." >&2; usage 1 >&2; }
      USER_NAME=$2; shift ;;
    --checkout) [ $# -ge 2 ] || { echo "--checkout needs a directory." >&2; usage 1 >&2; }
      CHECKOUT=$2; shift ;;
    --remove-from-docker-group) REMOVE_FROM_DOCKER_GROUP=1 ;;
    --sysbox-version) [ $# -ge 2 ] || { echo "--sysbox-version needs a version." >&2; usage 1 >&2; }
      SYSBOX_VERSION=${2#v}; shift ;;
    --sysbox-sha256) [ $# -ge 2 ] || { echo "--sysbox-sha256 needs a hash." >&2; usage 1 >&2; }
      SYSBOX_SHA256=$2; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown argument: $1" >&2; usage 1 >&2 ;;
  esac
  shift
done

step() { printf '\n▸ %s\n' "$*"; }
ok()   { printf '  ✓ %s\n' "$*"; }
warn() { printf '  ⚠️  %s\n' "$*" >&2; WARNED=1; }
die()  { printf '❌ %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
WARNED=0

[ "$(id -u)" = 0 ] || die "install-host.sh needs root: sudo $0 --user ${USER_NAME:-$(id -un)}"
[ -n "$USER_NAME" ] || { echo "--user is required." >&2; usage 1 >&2; }
id "$USER_NAME" >/dev/null 2>&1 || die "--user $USER_NAME: no such user."
[ -z "$SYSBOX_SHA256" ] || [ -n "$SYSBOX_VERSION" ] || die "--sysbox-sha256 needs --sysbox-version: the hash is of one release's .deb."
if [ -n "$CHECKOUT" ]; then
  # A system unit's command is in DIR, which NAME controls: a line break in it would add a directive of
  # NAME's choosing to root's unit (ExecStartPre=+…, run as root whatever User= says). INST-83.
  case $CHECKOUT in
    *[[:cntrl:]]*) die "--checkout: the directory's path has a control character (a line break, say): refused, as it would add lines to a system unit." ;;
  esac
  { [ -f "$CHECKOUT/install.sh" ] && [ -d "$CHECKOUT/drivers" ]; } ||
    die "--checkout $CHECKOUT: no claude-sandbox checkout (no install.sh and drivers/ there)."
  CHECKOUT=$(cd "$CHECKOUT" && pwd)
fi
[ "$(uname -s)" = Linux ] || die "install-host.sh sets up Linux hosts; on $(uname -s), install git, jq, curl and Docker yourself."

# The drivers' manifests, this copy's and never --checkout's, which NAME may write (INST-82): checked
# before anything changes, and with --checkout, the units they mark `system` and their commands in
# it, one a line (NAME<TAB>COMMAND). No driver's code runs here (INST-81). Read with the system's
# python3, which a host without it gets in the packages below first.
installer="$here/src/interfaces/driver/host/installer.py"
read_manifests() { SYSTEM_UNITS=$(python3 -I "$installer" system-units "$here" ${CHECKOUT:+"$CHECKOUT"}) || exit 1; }
SYSTEM_UNITS=""
if have python3; then read_manifests; manifests_read=1; else manifests_read=0; fi

step "Packages"
if have apt-get; then pkg_install() { DEBIAN_FRONTEND=noninteractive apt-get install -y "$@"; }
elif have dnf; then pkg_install() { dnf install -y "$@"; }
elif have pacman; then pkg_install() { pacman -S --noconfirm "$@"; }
elif have zypper; then pkg_install() { zypper install -y "$@"; }
else pkg_install() { return 1; }
fi
python_pkg=python3; have pacman && ! have apt-get && python_pkg=python
wanted=() packages=()
for pair in git:git jq:jq curl:curl python3:$python_pkg flock:util-linux; do
  cmd=${pair%%:*} pkg=${pair#*:}
  if have "$cmd"; then ok "$cmd"; else wanted+=("$cmd") packages+=("$pkg"); fi
done
if [ ${#packages[@]} -gt 0 ]; then
  have apt-get && apt-get update -q
  pkg_install "${packages[@]}" || die "Could not install ${packages[*]}: install them yourself and run this again."
  for cmd in "${wanted[@]}"; do have "$cmd" || die "$cmd is still missing after installing ${packages[*]}."; done
  ok "${wanted[*]} (installed)"
fi
[ "$manifests_read" = 1 ] || read_manifests

step "Docker"
if have docker; then ok docker
else
  curl -fsSL https://get.docker.com | sh && have docker || die "Docker's install script failed: see the error above."
  ok "docker (installed)"
fi

# The permissions plugin's docker option (off by default) runs its sandboxes under Sysbox, for a Docker
# daemon of its own. The same check as plugins/virtualization/plugin.py: the binary alone is not enough, Docker must list the runtime.
step "Sysbox"
sysbox_registered() { docker info --format '{{range $name, $_ := .Runtimes}}{{$name}} {{end}}' 2>/dev/null | grep -qw sysbox-runc; }
# A pinned version the caller asked for is a failure where it does not install, not a warning.
sysbox_failed() { if [ -n "$SYSBOX_VERSION" ]; then die "$1"; else warn "$1"; fi; }
# dpkg calls 0.7.1 "0.7.1.linux"; with no pin, any Sysbox will do.
sysbox_installed=$(dpkg-query -W -f='${Version}' sysbox-ce 2>/dev/null || true)
sysbox_pinned() { [ -z "$SYSBOX_VERSION" ] || [ "$sysbox_installed" = "$SYSBOX_VERSION.linux" ]; }
if have sysbox-runc && sysbox_pinned && sysbox_registered; then ok sysbox-runc
elif have sysbox-runc && sysbox_pinned; then
  warn "sysbox-runc is installed but Docker does not list it as a runtime: restart Docker (systemctl restart docker) once no containers run."
else
  if have sysbox-runc; then why="Sysbox ${sysbox_installed:-of an unknown version} is installed, not the pinned $SYSBOX_VERSION"
  else why="sysbox-runc is missing"; fi
  if ! have dpkg; then
    warn "$why, and this is no .deb host: install Sysbox (https://github.com/nestybox/sysbox/blob/master/docs/user-guide/install-package.md), or switch the permissions plugin's docker option off in your projects."
  else
    arch=$(dpkg --print-architecture)
    if [ -n "$SYSBOX_VERSION" ]; then
      deb="https://github.com/nestybox/sysbox/releases/download/v$SYSBOX_VERSION/sysbox-ce_$SYSBOX_VERSION.linux_$arch.deb"
    else
      # A token, where there is one (CI), spares the API's rate limit for anonymous callers.
      deb=$(curl -fsSL ${GITHUB_TOKEN:+-H "Authorization: Bearer $GITHUB_TOKEN"} https://api.github.com/repos/nestybox/sysbox/releases/latest \
        | jq -r --arg suffix "linux_$arch.deb" '.assets[].browser_download_url | select(endswith($suffix))') || deb=
    fi
    # Readable by apt's _apt user, or apt warns it downloads "unsandboxed as root".
    tmp=$(mktemp -d) && chmod 755 "$tmp"
    if [ -z "$deb" ] || ! curl -fsSLo "$tmp/sysbox.deb" "$deb"; then
      rm -rf "$tmp"
      sysbox_failed "Sysbox's .deb did not download (${deb:-no release found}): sandboxes with the permissions plugin's docker option on will not start until it installs."
    elif [ -n "$SYSBOX_SHA256" ] && ! printf '%s  %s\n' "$SYSBOX_SHA256" "$tmp/sysbox.deb" | sha256sum -c --status; then
      actual=$(sha256sum "$tmp/sysbox.deb" | cut -d' ' -f1)
      rm -rf "$tmp"
      die "Sysbox $SYSBOX_VERSION's .deb does not match --sysbox-sha256 $SYSBOX_SHA256 (it is $actual): not installed."
    # Its package restarts Docker: only right after finding no container running (INST-15); with
    # some, Sysbox is left as it is, and said (INST-108), pinned or not.
    elif [ -n "$(docker ps -q 2>/dev/null)" ]; then
      rm -rf "$tmp"
      warn "$why, and installing it restarts Docker: containers are running, so Sysbox is left as it is; stop them (docker ps) and run this again."
    # Sysbox upgrades by removing the old package first (its install-package.md).
    elif chmod 644 "$tmp/sysbox.deb" && { [ -z "$sysbox_installed" ] || apt-get remove -y sysbox-ce; } \
        && apt-get install -y "$tmp/sysbox.deb" && sysbox_registered; then
      rm -rf "$tmp"
      ok "sysbox-runc (installed${SYSBOX_VERSION:+ $SYSBOX_VERSION})"
    else
      rm -rf "$tmp"
      sysbox_failed "Sysbox did not install (see above): sandboxes with the permissions plugin's docker option on will not start until it does."
    fi
  fi
fi

# Docker's build cache must hold the image's layers (~3.5 GB, a few projects' variants), or
# BuildKit's garbage collector evicts them and nearly every session start rebuilds from scratch.
step "Docker's build cache"
daemon_json=${DOCKER_DAEMON_JSON:-/etc/docker/daemon.json}
status=0
done_msg=$("$here/src/orchestration/host/configure-build-cache.sh" python3 "$daemon_json") || status=$?
case $status in
  0) ok "$done_msg" ;;
  # Not JSON, or no object: stopped before changing it (INST-104).
  2) die "$daemon_json is not valid JSON or not a JSON object (see above): left unchanged; fix it and run this again." ;;
  3) warn "Docker's build cache is set ($daemon_json), but Docker was not restarted (see above): it takes the setting once restarted." ;;
  *) warn "Docker's build cache is not set (see above): the image may be rebuilt from scratch on most session starts." ;;
esac

# The docker group is root on this host (`docker run --privileged -v /:/host …`): NAME goes through
# the broker instead, a root service that runs only what claude-sandbox needs (src/broker/broker.py).
# Root's copy of it, never the checkout's, which NAME may write.
step "Docker broker"
broker_dir=${SANDBOX_BROKER_DIR:-/usr/local/lib/claude-sandbox}
unit_dir=${SYSTEMD_UNIT_DIR:-/etc/systemd/system}
polkit_dir=${POLKIT_RULES_DIR:-/etc/polkit-1/rules.d}
in_docker_group() { id -nG "$USER_NAME" | tr ' ' '\n' | grep -qx docker; }
# write_if_changed <file>: stdin into <file> (mode 644), unless it says that already; CHANGED=1 if not.
write_if_changed() {
  local tmp
  tmp=$(mktemp)
  cat >"$tmp"
  if cmp -s "$tmp" "$1"; then rm -f "$tmp"; else mv "$tmp" "$1" && chmod 644 "$1" && CHANGED=1; fi
}
if [ "$USER_NAME" = root ]; then
  ok "root runs Docker itself: no broker"
elif ! have systemctl || [ ! -d "${SYSTEMD_RUNTIME_DIR:-/run/systemd/system}" ]; then
  warn "No systemd here, so no Docker broker: $USER_NAME needs the docker group, which is root on this host."
  if in_docker_group; then ok "$USER_NAME is in the docker group"
  else usermod -aG docker "$USER_NAME" && ok "$USER_NAME added to the docker group (it applies at their next login)"
  fi
else
  CHANGED=0
  mkdir -p "$broker_dir" && chmod 755 "$broker_dir"
  write_if_changed "$broker_dir/broker.py" <"$here/src/broker/broker.py"
  write_if_changed "$broker_dir/sandbox_api.py" <"$here/src/broker/sandbox_api.py"
  write_if_changed "$unit_dir/claude-sandbox-broker.socket" <<UNIT
# install-host.sh's: claude-sandbox's Docker broker, which only $USER_NAME may reach.
[Unit]
Description=claude-sandbox's Docker broker socket, for $USER_NAME

[Socket]
ListenStream=/run/claude-sandbox/broker.sock
SocketUser=$USER_NAME
SocketMode=0600
DirectoryMode=0755

[Install]
WantedBy=sockets.target
UNIT
  # No mount namespace of its own (PrivateTmp, ProtectSystem…): the mounts it stages are for dockerd.
  write_if_changed "$unit_dir/claude-sandbox-broker.service" <<UNIT
# install-host.sh's: claude-sandbox's Docker broker (src/broker/broker.py), as root, for $USER_NAME.
[Unit]
Description=claude-sandbox's Docker broker, for $USER_NAME
Requires=claude-sandbox-broker.socket
After=docker.service

[Service]
ExecStart=$(command -v python3) -I $broker_dir/broker.py --user $USER_NAME
# A restart (new code) leaves the running sessions' docker clients be: they hold the sessions' stdio.
KillMode=process
UNIT
  if [ "$CHANGED" = 1 ]; then
    systemctl daemon-reload
    systemctl enable --now claude-sandbox-broker.socket
    systemctl try-restart claude-sandbox-broker.service  # one running goes on the new code
    ok "Docker broker for $USER_NAME (set up: /run/claude-sandbox/broker.sock)"
  else
    systemctl is-active --quiet claude-sandbox-broker.socket || systemctl enable --now claude-sandbox-broker.socket
    ok "Docker broker for $USER_NAME"
  fi
  if ! in_docker_group; then ok "$USER_NAME is not in the docker group"
  elif [ "$REMOVE_FROM_DOCKER_GROUP" = 1 ]; then
    gpasswd -d "$USER_NAME" docker >/dev/null && ok "$USER_NAME taken out of the docker group (it applies at their next login)"
  else
    warn "$USER_NAME is in the docker group, which is root on this host, and the broker does without it: run this with --remove-from-docker-group (or: gpasswd -d $USER_NAME docker)."
  fi
fi

# The drivers' units their manifests mark `system`, as system units, for a NAME whose install.sh
# cannot register them as user units (no systemd user session). Each runs as NAME, the checkout's
# command, as the user unit would; of the manifest, only its name, description, command and the
# units it starts after (INST-83).
if [ -n "$CHECKOUT" ]; then
  step "The drivers' system units"
  # A system unit registered here before whose driver no longer declares that it may run as one (the
  # delegation service's, ORC-76): stopped, disabled and removed, so that its user unit takes over (INST-143).
  if have systemctl && [ -d "${SYSTEMD_RUNTIME_DIR:-/run/systemd/system}" ]; then
    stale=$(python3 -I "$installer" stale-system-units "$here" "$unit_dir") || exit 1
    for unit in $stale; do
      systemctl disable --now "$unit" || true
      rm -f "$unit_dir/$unit"
      systemctl daemon-reload
      ok "$unit: no longer a system unit (its driver runs it as $USER_NAME's user unit): stopped, disabled and removed"
    done
  fi
  mapfile -t units < <(printf '%s' "$SYSTEM_UNITS")
  if [ ${#units[@]} = 0 ]; then
    ok "no driver declares a unit that may run as a system unit"
  elif ! have systemctl || [ ! -d "${SYSTEMD_RUNTIME_DIR:-/run/systemd/system}" ]; then
    for row in "${units[@]}"; do
      warn "No systemd here: ${row%%$'\t'*} not registered; start ${row#*$'\t'} as $USER_NAME yourself."
    done
  else
    # PATH with NAME's own tools (uv, in ~/.local/bin): what the units start runs docker, uv, git and jq.
    home=$(getent passwd "$USER_NAME" 2>/dev/null | cut -d: -f6 || true)
    path="${home:+$home/.local/bin:}/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    # No home (INST-86, INST-87): the system directories alone, and said, since uv is not on them.
    [ -n "$home" ] || warn "$USER_NAME has no home directory, so the system units will not find commands in ~/.local/bin (uv among them)."
    for row in "${units[@]}"; do
      unit=${row%%$'\t'*}
      text=$(python3 -I "$installer" system-unit "$here" "$unit" "$CHECKOUT" "$USER_NAME" "$path") || exit 1
      CHANGED=0
      write_if_changed "$unit_dir/$unit" <<<"$text"
      if [ "$CHANGED" = 1 ]; then
        systemctl daemon-reload
        systemctl enable --now "$unit"
        systemctl try-restart "$unit"
        ok "$unit (set up: $CHECKOUT, as $USER_NAME)"
      else
        systemctl is-active --quiet "$unit" || systemctl enable --now "$unit"
        ok "$unit"
      fi
      # Read, never touched (a home directory): NAME's install.sh disables it, next time it runs.
      if [ -n "$home" ] && [ -f "$home/.config/systemd/user/$unit" ]; then
        warn "$USER_NAME also has a user unit $unit beside the system one: run ./install.sh as $USER_NAME, which disables it."
      fi
    done
    # The web UI's Update and restart runs as NAME and restarts these units (WEB-236): polkit lets
    # NAME restart them, nothing else (INST-96, INST-97). polkitd reads rules.d as it changes.
    names=$(for row in "${units[@]}"; do printf '%s ' "${row%%$'\t'*}"; done)
    if [ -d "$polkit_dir" ]; then
      text=$(python3 -I "$installer" polkit-rule "$here" "$USER_NAME") || exit 1
      write_if_changed "$polkit_dir/50-claude-sandbox.rules" <<<"$text"
      ok "$USER_NAME may restart ${names% } (polkit: $polkit_dir/50-claude-sandbox.rules)"
    else
      warn "No polkit rules here ($polkit_dir: no polkit, or one older than 0.106): $USER_NAME cannot restart ${names% }, so Update and restart says so; after an update, run: sudo systemctl restart ${names% }"
    fi
  fi
fi

step "Done"
if [ "$WARNED" = 1 ]; then
  printf '  Set up, but for what is said above. Now, as %s: ./install.sh\n' "$USER_NAME"
else
  printf '  Now, as %s: ./install.sh\n' "$USER_NAME"
fi
