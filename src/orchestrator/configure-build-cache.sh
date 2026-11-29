#!/usr/bin/env bash
# configure-build-cache.sh PYTHON [DAEMON_JSON]: give Docker's build cache room for the image.
#
# BuildKit's garbage collector keeps a few GB of build cache by default, less than the image's
# plugin layer alone, so each build evicted the last one's layers (#146). When DAEMON_JSON
# (default /etc/docker/daemon.json) keeps less than 40GB, this sets builder.gc to 40GB, keeps what
# else the file says (the old file as DAEMON_JSON.bak), and restarts Docker, under whatever runs on
# it: a one-off, the next install finds it set. $SUDO runs what needs root (install.sh's "sudo");
# $ROOT=0 says there is none (no root, no sudo without a password): then it is only said.
set -euo pipefail
python=$1 file=${2:-/etc/docker/daemon.json} sudo=${SUDO-}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

new=$("$python" -I "$here/image.py" configure-cache "$file") || exit 1
if [ -z "$new" ]; then
  echo "Docker's build cache keeps 40GB or more ($file)"
  exit 0
fi
# No root ($ROOT=0: neither root nor sudo without a password): what an administrator should do.
if [ "${ROOT:-1}" = 0 ]; then
  echo "This user cannot change $file (no root, no sudo): have an administrator set" \
    '"builder": {"gc": {"enabled": true, "defaultKeepStorage": "40GB"}}' "in it and restart Docker (sudo systemctl restart docker)." >&2
  exit 1
fi
$sudo mkdir -p "$(dirname "$file")"
[ ! -e "$file" ] || $sudo cp -p "$file" "$file.bak"
printf '%s\n' "$new" | $sudo tee "$file" >/dev/null
if command -v systemctl >/dev/null 2>&1 && systemctl cat docker.service >/dev/null 2>&1; then
  $sudo systemctl restart docker
elif command -v service >/dev/null 2>&1; then
  $sudo service docker restart
else
  echo "Set Docker's build cache to 40GB in $file, but found no way to restart Docker: restart it yourself." >&2
  exit 1
fi
echo "Docker's build cache set to 40GB ($file) and Docker restarted"
