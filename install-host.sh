#!/usr/bin/env bash
# The machine-wide setup that ./install.sh needs, for the user who will run it: root only.
#
#   sudo ./install-host.sh --user NAME [--remove-from-docker-group] [--sysbox-version VERSION [--sysbox-sha256 HASH]]
#                          [--network-range CIDR]
#
#   --user NAME           who runs the sandboxes, an ordinary user: through Docker's broker, set up for them
#   --remove-from-docker-group  take NAME out of the docker group (root on this host): the broker does without it
#   --sysbox-version V    install Sysbox V (e.g. 0.7.1), not its latest, in place of another; fails if it does not
#                         (running containers leave Sysbox as it is, and that is said)
#   --sysbox-sha256 HASH  the .deb's sha256: refused when it differs (needs --sysbox-version)
#   --network-range CIDR  where the containers' networks get their addresses: IPv4, /12 to /20, no route of this
#                         host in it. Without it: the range an earlier run set, else 10.213.0.0/16
#
# It installs git, jq, curl and python3 with the system's package manager, Docker Engine and its compose plugin with
# Docker's script (https://get.docker.com), Sysbox (.deb hosts) from its GitHub releases, gives
# Docker's build cache 40GB (/etc/docker/daemon.json), and sets up claude-sandbox's Docker broker
# (src/broker/, copied to a root-owned directory, on a systemd socket only NAME may open): NAME runs sandboxes
# through it rather than the docker group. It writes the compose file of the services' stack for NAME
# (/etc/claude-sandbox/compose.yml) and a system unit that brings the stack up at each boot; ./install.sh builds the
# image the stack runs. A Docker Engine older than 28.0 stops it.
# It restarts Docker only right after finding no container running but the services': these it removes for
# that time, and brings up again whatever comes of it. With others running, Sysbox and the build cache are
# left as they are, and said.
# The broker and the stack are one user's: run for another NAME, it says whose sandbox no longer works.
# A daemon.json that is no JSON object stops it, unchanged. It touches no home directory and needs
# nothing from ./install.sh (no venv), so root can run it from a copy it owns rather than from the
# service user's checkout. Safe to run again: a second run with the same arguments changes nothing.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
USER_NAME="" SYSBOX_VERSION="" SYSBOX_SHA256="" REMOVE_FROM_DOCKER_GROUP=0

usage() { sed -n '2,28p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
while [ $# -gt 0 ]; do
  case "$1" in
    --user) [ $# -ge 2 ] || { echo "--user needs a name." >&2; usage 1 >&2; }
      USER_NAME=$2; shift ;;
    --remove-from-docker-group) REMOVE_FROM_DOCKER_GROUP=1 ;;
    --sysbox-version) [ $# -ge 2 ] || { echo "--sysbox-version needs a version." >&2; usage 1 >&2; }
      SYSBOX_VERSION=${2#v}; shift ;;
    --sysbox-sha256) [ $# -ge 2 ] || { echo "--sysbox-sha256 needs a hash." >&2; usage 1 >&2; }
      SYSBOX_SHA256=$2; shift ;;
    --network-range) [ $# -ge 2 ] || { echo "--network-range needs a range (CIDR)." >&2; usage 1 >&2; }
      NETWORK_RANGE=$2; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown argument: $1" >&2; usage 1 >&2 ;;
  esac
  shift
done

step() { printf '\n▸ %s\n' "$*"; }
ok()   { printf '  ✓ %s\n' "$*"; }
warn() { printf '⚠️  install-host.sh: %s\n' "$*" >&2; WARNED=1; }
die()  { printf '❌ install-host.sh: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
WARNED=0

[ "$(id -u)" = 0 ] || die "install-host.sh needs root: sudo $0 --user ${USER_NAME:-$(id -un)}"
[ -n "$USER_NAME" ] || { echo "--user is required." >&2; usage 1 >&2; }
id "$USER_NAME" >/dev/null 2>&1 || die "--user $USER_NAME: no such user."
# The sandbox's containers run as NAME: as root, what gets out of one would be root on this host (INST-10, SEC-110).
[ "$(id -u "$USER_NAME")" != 0 ] || die "--user $USER_NAME is root (uid 0): name an ordinary user, whom the sandboxes' containers run as."
[ -z "$SYSBOX_SHA256" ] || [ -n "$SYSBOX_VERSION" ] || die "--sysbox-sha256 needs --sysbox-version: the hash is of one release's .deb."
[ "$(uname -s)" = Linux ] || die "install-host.sh sets up Linux hosts; on $(uname -s), install git, jq, curl and Docker yourself."
# The broker of the version before the services' stack is moved over by the migration script alone (MIG-02). A copy that this script began and did not
# finish (.unfinished) is none of that version's.
broker_dir=${SANDBOX_BROKER_DIR:-/usr/local/lib/claude-sandbox}
if [ -e "$broker_dir/broker.py" ] && [ ! -e "$broker_dir/stack.py" ] && [ ! -e "$broker_dir/.unfinished" ]; then
  die "$broker_dir is the Docker broker of an earlier version, which is to be moved over first. Run: sudo $here/migrate-to-stack.py --user $USER_NAME, then this again."
fi

# The drivers' manifests, this copy's: checked before anything changes (INST-59). No driver's code
# runs here (INST-81). Read with the system's python3, which a host without it gets in the packages
# below first.
installer="$here/src/interfaces/driver/host/installer.py"
# -B: root leaves no bytecode in NAME's checkout, where NAME could not remove or renew it (INST-16).
read_manifests() { python3 -I -B "$installer" check "$here" || exit 1; }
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
for pair in git:git jq:jq curl:curl python3:$python_pkg; do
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
# The services' stack is a compose project (INST-08).
if docker compose version >/dev/null 2>&1; then ok "docker compose"
else
  { ! have apt-get || apt-get update -q; } && pkg_install docker-compose-plugin && docker compose version >/dev/null 2>&1 ||
    die "Docker's compose plugin is missing (docker compose version), which the sandbox's services need: install Docker's package docker-compose-plugin (https://docs.docker.com/compose/install/linux/) and run this again."
  ok "docker compose (installed)"
fi
# Nothing but packages is changed yet: what stops it here leaves the host as it was (INST-145, INST-146).
engine=$(docker version --format '{{.Server.Version}}' 2>/dev/null) || engine=
if ! [[ "$engine" =~ ^[0-9]+ ]]; then
  warn "Docker does not say its version, so whether it is Engine 28.0 or later, which the sandboxes need, is not checked: is it running (systemctl status docker)?"
elif [ "${BASH_REMATCH[0]}" -lt 28 ]; then
  die "Docker Engine $engine is too old: the sandboxes need 28.0 or later. Upgrade it (https://docs.docker.com/engine/install/) and run this again."
else ok "Docker Engine $engine"
fi

step "The address range of the containers' networks"
unit_dir=${SYSTEMD_UNIT_DIR:-/etc/systemd/system}
range=$(python3 -I -B "$here/src/broker/network_range.py" "$unit_dir/claude-sandbox-broker.service" ${NETWORK_RANGE+"$NETWORK_RANGE"}) || exit 1
ok "$range"

# Docker is restarted, or Sysbox's package installed, only where nothing runs but the services' containers, which are removed for it
# and brought back however it ends (INST-15, INST-151).
make_way() { python3 -I -B "$here/src/broker/stack.py" make-way; }
services_back() {
  python3 -I -B "$here/src/broker/stack.py" back ||
    warn "the sandbox's services are down: they were removed for Docker's restart and did not come up again (see above). Once Docker runs, bring them up: systemctl restart claude-sandbox-stack.service"
}
trap services_back EXIT

# The permissions plugin's docker option (off by default) runs its sandboxes under Sysbox, for a Docker
# daemon of its own. The same check as plugins/virtualization/plugin.py: the binary alone is not enough, Docker must list the runtime.
step "Sysbox"
sysbox_registered() { docker info --format '{{range $name, $_ := .Runtimes}}{{$name}} {{end}}' 2>/dev/null | grep -qw sysbox-runc; }
# A pinned version the caller asked for is a failure where it does not install, not a warning.
sysbox_failed() { if [ -n "$SYSBOX_VERSION" ]; then die "$1"; else warn "$1"; fi; }
# dpkg calls 0.7.1 "0.7.1.linux"; with no pin, any Sysbox will do.
sysbox_state=
# A package whose first unpacking was cut short has no version yet: apart by a character that neither has.
IFS='|' read -r sysbox_installed sysbox_state < <(dpkg-query -W -f='${Version}|${db:Status-Status}\n' sysbox-ce 2>/dev/null) || true
case $sysbox_state in not-installed|config-files) sysbox_installed='' sysbox_state='' ;; esac
# Begun and not finished, as a package whose scripts fail or whose installation or removal was killed is left: its programs may be there, and
# Docker is not told of them.
sysbox_whole() { [ -z "$sysbox_state" ] || [ "$sysbox_state" = installed ]; }
# What dpkg has of it out of the way of the one to be installed: Sysbox upgrades by removing the old package first (its install-package.md).
# One that was only begun apt does not remove: dpkg itself does, as far as it came, though it wants it reinstalled first. What else a run of dpkg's
# that was killed left to do, notes of its own among it, apt would ask the user to finish (INST-153).
sysbox_removed() {
  sysbox_whole || dpkg --remove --force-remove-reinstreq sysbox-ce || return 1
  if ! sysbox_whole || compgen -G '/var/lib/dpkg/updates/[0-9]*' >/dev/null; then dpkg --configure -a || return 1; fi
  ! sysbox_whole || [ -z "$sysbox_installed" ] || apt-get remove -y sysbox-ce
}
sysbox_pinned() { [ -z "$SYSBOX_VERSION" ] || [ "$sysbox_installed" = "$SYSBOX_VERSION.linux" ]; }
if have sysbox-runc && sysbox_whole && sysbox_pinned && sysbox_registered; then ok sysbox-runc
elif have sysbox-runc && sysbox_whole && sysbox_pinned; then
  warn "sysbox-runc is installed but Docker does not list it as a runtime: restart Docker (systemctl restart docker) once no containers run."
else
  if ! sysbox_whole; then why="Sysbox${sysbox_installed:+ $sysbox_installed} is only half installed (dpkg: $sysbox_state), as an attempt that failed or was cut short left it"
  elif have sysbox-runc; then why="Sysbox ${sysbox_installed:-of an unknown version} is installed, not the pinned $SYSBOX_VERSION"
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
    # Its package restarts Docker, and installs beside no container: only right after finding none running but the services'
    # (INST-15), which make way; with others, Sysbox is left as it is, and said (INST-108), pinned or not.
    elif ! make_way; then
      rm -rf "$tmp"
      warn "$why, and installing it restarts Docker: containers are running, so Sysbox is left as it is; stop them (docker ps) and run this again."
    elif chmod 644 "$tmp/sysbox.deb" && sysbox_removed \
        && apt-get install -y "$tmp/sysbox.deb" && sysbox_registered; then
      rm -rf "$tmp"
      ok "sysbox-runc (installed${SYSBOX_VERSION:+ $SYSBOX_VERSION})"
    else
      rm -rf "$tmp"
      sysbox_failed "Sysbox did not install (see above): sandboxes with the permissions plugin's docker option on will not start until it does. Its package installs beside no container, not even one that has ended (docker ps --all): remove those there are and run this again."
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
services_back
trap - EXIT

# The docker group is root on this host (`docker run --privileged -v /:/host …`): NAME goes through
# the broker instead, a root service that runs only what claude-sandbox needs (src/broker/broker.py).
# Root's copy of it, never the checkout's, which NAME may write.
step "Docker broker"
# Without a broker each user's own docker makes the networks, from the range their environment says.
range_unset() {
  [ -z "${NETWORK_RANGE+x}" ] || warn "--network-range is the broker's, and there is none here: set CLAUDE_SANDBOX_NETWORK_RANGE=$range in the environment sandboxes are started in."
}
in_docker_group() { id -nG "$USER_NAME" | tr ' ' '\n' | grep -qx docker; }
# write_if_changed <file>: stdin into <file> (mode 644), unless it says that already; CHANGED=1 if not.
write_if_changed() {
  local tmp
  tmp=$(mktemp)
  cat >"$tmp"
  if [ ! -L "$1" ] && cmp -s "$tmp" "$1"; then rm -f "$tmp"; else : >"$unfinished" && mv "$tmp" "$1" && chmod 644 "$1" && CHANGED=1; fi
}
if ! have systemctl || [ ! -d "${SYSTEMD_RUNTIME_DIR:-/run/systemd/system}" ]; then
  warn "No systemd here, so no Docker broker: $USER_NAME needs the docker group, which is root on this host."
  range_unset
  if in_docker_group; then ok "$USER_NAME is in the docker group"
  else usermod -aG docker "$USER_NAME" && ok "$USER_NAME added to the docker group (it applies at their next login)"
  fi
else
  # Both are there once on a machine: whose they were is said before they are another's (STK-18).
  compose_dir=${SANDBOX_COMPOSE_DIR:-/etc/claude-sandbox}
  before=$(sed -n '/^ *user: *"[0-9]*:/{s/^ *user: *"\([0-9]*\):.*/\1/p;q}' "$compose_dir/compose.yml" 2>/dev/null) || before=
  if [ -n "$before" ] && [ "$before" != "$(id -u "$USER_NAME")" ]; then
    whose=$(id -nu "$before" 2>/dev/null) || whose="uid $before"
    warn "this machine's Docker broker and the services' stack are $USER_NAME's from now on, one user's at a time: the sandbox of $whose no longer works."
  fi
  mkdir -p "$broker_dir" && chmod 755 "$broker_dir"
  # There from the first file that changes until systemd has all of it: what a run that was cut short in between wrote is as good as new to the next.
  unfinished="$broker_dir/.unfinished"
  AGAIN=0
  [ ! -e "$unfinished" ] || AGAIN=1
  CHANGED=$AGAIN
  mkdir -p "$broker_dir/common/host" && chmod 755 "$broker_dir/common" "$broker_dir/common/host"
  for file in common/__init__.py common/host/__init__.py; do write_if_changed "$broker_dir/$file" <"$here/src/$file"; done  # its log lines (LOG-08)
  for file in broker.py sandbox_api.py mounts.py stack.py; do write_if_changed "$broker_dir/$file" <"$here/src/broker/$file"; done
  write_if_changed "$unit_dir/claude-sandbox-broker.socket" <<UNIT
# install-host.sh's: claude-sandbox's Docker broker, which only $USER_NAME may reach.
[Unit]
Description=claude-sandbox's Docker broker socket, for $USER_NAME

[Socket]
ListenStream=/run/claude-sandbox/broker.sock
# The stack's operations alone, in a directory that no container has (SEC-123).
ListenStream=/run/claude-sandbox-host/stack.sock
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
ExecStart=$(command -v python3) -I $broker_dir/broker.py --user $USER_NAME --network-range $range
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
  # A socket that listens stays the user's it was made for, whatever its unit says by now: made anew for NAME, and the broker with it (STK-18).
  # Asked of the sockets themselves: a run that was cut short may have written the unit alone. So is the stack's, which a socket unit of before had not.
  sockets=${SYSTEMD_RUNTIME_DIR:-/run/systemd/system}/../..
  broker_socket=$sockets/claude-sandbox/broker.sock
  if [ -S "$broker_socket" ] && { [ "$(stat -c %u "$broker_socket")" != "$(id -u "$USER_NAME")" ] || [ ! -S "$sockets/claude-sandbox-host/stack.sock" ]; }; then
    systemctl daemon-reload
    systemctl restart claude-sandbox-broker.socket
    ok "Docker broker's socket (made anew: it was another user's, or an earlier version's)"
  fi

  # The services' stack (ARCHITECTURE.md, The stack): root's compose file for NAME, written anew from this copy's template,
  # and the unit that brings it up at each boot (STK-02, STK-03). It is not brought up here: ./install.sh builds its image.
  CHANGED=0
  user_home=$(getent passwd "$USER_NAME" | cut -d: -f6)
  compose=$(python3 -I -B "$here/src/broker/stack.py" render "$here/src/broker/compose.yml" "$(id -u "$USER_NAME")" "$(id -g "$USER_NAME")" "$user_home" "$range") ||
    die "the compose file of the services' stack could not be made (see above)."
  mkdir -p "$compose_dir" && chmod 755 "$compose_dir"
  write_if_changed "$compose_dir/compose.yml" <<<"$compose"
  COMPOSE_CHANGED=$CHANGED CHANGED=$AGAIN
  write_if_changed "$unit_dir/claude-sandbox-stack.service" <<UNIT
# install-host.sh's: claude-sandbox's services (src/broker/stack.py), in containers, for $USER_NAME.
[Unit]
Description=claude-sandbox's services, for $USER_NAME
Requires=docker.service
After=docker.service remote-fs.target claude-sandbox-broker.socket

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$(command -v python3) -I $broker_dir/stack.py up

[Install]
WantedBy=multi-user.target
UNIT
  if [ "$CHANGED" = 1 ]; then
    systemctl daemon-reload
    systemctl enable claude-sandbox-stack.service
  else
    systemctl is-enabled --quiet claude-sandbox-stack.service || systemctl enable claude-sandbox-stack.service
  fi
  rm -f "$unfinished"
  if [ "$CHANGED$COMPOSE_CHANGED" = 00 ]; then ok "The services' stack for $USER_NAME ($compose_dir/compose.yml)"
  else ok "The services' stack for $USER_NAME (set up: $compose_dir/compose.yml; ./install.sh brings it up)"
  fi

  if ! in_docker_group; then ok "$USER_NAME is not in the docker group"
  elif [ "$REMOVE_FROM_DOCKER_GROUP" = 1 ]; then
    gpasswd -d "$USER_NAME" docker >/dev/null && ok "$USER_NAME taken out of the docker group (it applies at their next login)"
  else
    warn "$USER_NAME is in the docker group, which is root on this host, and the broker does without it: run this with --remove-from-docker-group (or: gpasswd -d $USER_NAME docker)."
  fi
fi

step "Done"
if [ "$WARNED" = 1 ]; then
  printf '  Set up, but for what is said above. Now, as %s: ./install.sh\n' "$USER_NAME"
else
  printf '  Now, as %s: ./install.sh\n' "$USER_NAME"
fi
