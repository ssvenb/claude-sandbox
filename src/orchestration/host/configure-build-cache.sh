#!/usr/bin/env bash
# configure-build-cache.sh PYTHON [DAEMON_JSON]: give Docker's build cache room for the image.
#
# BuildKit's garbage collector keeps a few GB of build cache by default, less than the image's
# plugin layer alone, so each build evicted the last one's layers (#146). When DAEMON_JSON
# (default /etc/docker/daemon.json) keeps less than 40GB, this sets builder.gc to 40GB, keeps what
# else the file says (the old file as DAEMON_JSON.bak), and restarts Docker: a one-off, the next
# run finds it set. Never under running containers but the services': then it changes nothing and says so.
# The services' make way for it (src/broker/stack.py), and install-host.sh, which runs it, as root, has them
# brought back. Its status: 0 set (or set already); 1 other containers run, nothing
# changed (INST-41); 2 the file is no JSON object, nothing changed (INST-104); 3 set, but Docker
# not restarted (no way to found, or it did not start: the next run starts it).
set -euo pipefail
python=$1 file=${2:-/etc/docker/daemon.json}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# Sysbox's package has just restarted Docker too: systemd refuses a unit started too often within a minute, and
# leaves it down, unless its count is reset.
reset_starts() { systemctl reset-failed docker.service 2>/dev/null || true; }
restart_docker() {
  if command -v systemctl >/dev/null 2>&1 && systemctl cat docker.service >/dev/null 2>&1; then
    systemctl restart docker || down
  elif command -v service >/dev/null 2>&1; then
    service docker restart || down
  else
    echo "Set Docker's build cache to 40GB in $file, but found no way to restart Docker: restart it yourself." >&2
    exit 3
  fi
}
down() {
  echo "Docker did not start and is down (see above, and journalctl -u docker.service): once that is solved, run this again." >&2
  exit 3
}

# -B: root leaves no bytecode in the checkout it runs from (INST-16).
new=$("$python" -I -B "$here/image.py" configure-cache "$file") || exit 2
if [ -z "$new" ]; then
  # Failed, as an earlier run's restart may have left it.
  if [ "$(systemctl show -p ActiveState --value docker.service 2>/dev/null)" = failed ]; then reset_starts; restart_docker; fi
  echo "Docker's build cache keeps 40GB or more ($file)"
  exit 0
fi
reset_starts
# Its restart right after finding no container running but the services' (INST-15, INST-41, INST-151).
if ! "$python" -I -B "$here/../../broker/stack.py" make-way; then
  echo "Setting Docker's build cache restarts Docker, and containers are running: $file left unchanged; stop them (docker ps) and run this again." >&2
  exit 1
fi
mkdir -p "$(dirname "$file")"
[ ! -e "$file" ] || cp -p "$file" "$file.bak"
printf '%s\n' "$new" >"$file"
restart_docker
echo "Docker's build cache set to 40GB ($file) and Docker restarted"
