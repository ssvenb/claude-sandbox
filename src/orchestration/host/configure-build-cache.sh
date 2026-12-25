#!/usr/bin/env bash
# configure-build-cache.sh PYTHON [DAEMON_JSON]: give Docker's build cache room for the image.
#
# BuildKit's garbage collector keeps a few GB of build cache by default, less than the image's
# plugin layer alone, so each build evicted the last one's layers (#146). When DAEMON_JSON
# (default /etc/docker/daemon.json) keeps less than 40GB, this sets builder.gc to 40GB, keeps what
# else the file says (the old file as DAEMON_JSON.bak), and restarts Docker: a one-off, the next
# run finds it set. Never under running containers: then it changes nothing and says so.
# install-host.sh runs it, as root. Its status: 0 set (or set already); 1 containers run, nothing
# changed (INST-41); 2 the file is no JSON object, nothing changed (INST-104); 3 set, but Docker
# not restarted (no way to found).
set -euo pipefail
python=$1 file=${2:-/etc/docker/daemon.json}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# -B: root leaves no bytecode in the checkout it runs from (INST-16).
new=$("$python" -I -B "$here/image.py" configure-cache "$file") || exit 2
if [ -z "$new" ]; then
  echo "Docker's build cache keeps 40GB or more ($file)"
  exit 0
fi
# Its restart right after finding no container running (INST-15, INST-41).
if command -v docker >/dev/null 2>&1 && [ -n "$(docker ps -q 2>/dev/null)" ]; then
  echo "Setting Docker's build cache restarts Docker, and containers are running: $file left unchanged; stop them (docker ps) and run this again." >&2
  exit 1
fi
mkdir -p "$(dirname "$file")"
[ ! -e "$file" ] || cp -p "$file" "$file.bak"
printf '%s\n' "$new" >"$file"
if command -v systemctl >/dev/null 2>&1 && systemctl cat docker.service >/dev/null 2>&1; then
  systemctl restart docker
elif command -v service >/dev/null 2>&1; then
  service docker restart
else
  echo "Set Docker's build cache to 40GB in $file, but found no way to restart Docker: restart it yourself." >&2
  exit 3
fi
echo "Docker's build cache set to 40GB ($file) and Docker restarted"
