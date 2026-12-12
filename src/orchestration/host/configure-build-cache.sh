#!/usr/bin/env bash
# configure-build-cache.sh PYTHON [DAEMON_JSON]: give Docker's build cache room for the image.
#
# BuildKit's garbage collector keeps a few GB of build cache by default, less than the image's
# plugin layer alone, so each build evicted the last one's layers (#146). When DAEMON_JSON
# (default /etc/docker/daemon.json) keeps less than 40GB, this sets builder.gc to 40GB, keeps what
# else the file says (the old file as DAEMON_JSON.bak), and restarts Docker: a one-off, the next
# run finds it set. Never under running containers: checked before the file is written and again
# right before the restart (INST-15); either time it leaves the file as it was, says so and exits 1
# (INST-41). Exits 3, the file untouched, where it is not valid JSON or not a JSON object (INST-104).
# install-host.sh runs it, as root.
set -euo pipefail
python=$1 file=${2:-/etc/docker/daemon.json}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

status=0
new=$("$python" -I "$here/image.py" configure-cache "$file") || status=$?
[ "$status" = 0 ] || exit "$status"
if [ -z "$new" ]; then
  echo "Docker's build cache keeps 40GB or more ($file)"
  exit 0
fi
containers_running() { command -v docker >/dev/null 2>&1 && [ -n "$(docker ps -q 2>/dev/null)" ]; }
running_said="Setting Docker's build cache restarts Docker, and containers are running: stop them (docker ps) and run this again."
if containers_running; then
  echo "$running_said" >&2
  exit 1
fi
mkdir -p "$(dirname "$file")"
had_file=0
if [ -e "$file" ]; then had_file=1; cp -p "$file" "$file.bak"; fi
printf '%s\n' "$new" >"$file"
# Containers started since the check above: the old file back, and no restart.
if containers_running; then
  if [ "$had_file" = 1 ]; then cp -p "$file.bak" "$file"; else rm -f "$file"; fi
  echo "$running_said $file is left as it was." >&2
  exit 1
fi
if command -v systemctl >/dev/null 2>&1 && systemctl cat docker.service >/dev/null 2>&1; then
  systemctl restart docker
elif command -v service >/dev/null 2>&1; then
  service docker restart
else
  echo "Set Docker's build cache to 40GB in $file, but found no way to restart Docker: restart it yourself." >&2
  exit 1
fi
echo "Docker's build cache set to 40GB ($file) and Docker restarted"
