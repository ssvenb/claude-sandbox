#!/bin/sh
# ASM-11: a container on host networking gets the host's hostname from gethostname(), so the gcp-vm
# broker's host_id label stays the same as on the host (rebuilds E5, with Python's gethostname()).
set -u
here=$(cd "$(dirname "$0")" && pwd); mkdir -p "$here/results"
img=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
uid=$(id -u); gid=$(id -g)
main() {
  echo "# $(date -u +%FT%TZ) docker $(docker version --format '{{.Server.Version}}') kernel $(uname -r)"
  r() { docker run --rm --user $uid:$gid -v "$here:/e:ro" "$@"; }
  python3 "$here/host_id.py" "host"
  r --network host $img python3 /e/host_id.py "host network, 1st container"
  r --network host $img python3 /e/host_id.py "host network, re-created"
  r --network host --userns host --init --cap-drop ALL --security-opt no-new-privileges $img python3 /e/host_id.py "host network, A' flags"
  r $img python3 /e/host_id.py "bridge, 1st container"
  r $img python3 /e/host_id.py "bridge, re-created"
  r --hostname "$(hostname)" $img python3 /e/host_id.py "bridge, --hostname set to the host's"
  echo "--- UTS namespaces (own one even with host network, as Docker's reference says)"
  echo "  host: $(readlink /proc/self/ns/uts)"
  r --network host $img readlink /proc/self/ns/uts | sed 's/^/  host network: /'
}
main 2>&1 | tee "$here/results/run.log"
