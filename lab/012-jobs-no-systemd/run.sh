#!/bin/sh
# ASM-12: the real job runner in a host-side-like container without systemd (rebuilds the wiki's E4),
# and, for comparison, on this machine itself. Writes results/run.log.
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
mkdir -p "$here/results"; exec > "$here/results/run.log" 2>&1
echo "date: $(date -u +%FT%TZ)  commit: $(git -C "$repo" rev-parse --short HEAD)  docker: $(docker version -f '{{.Server.Version}}')  kernel: $(uname -r)"
docker build -q -t lab012:img "$here" >/dev/null
echo "== (a) in the container: --user $(id -u):$(id -g) --userns host --network host --init --cap-drop ALL --security-opt no-new-privileges"
docker run --rm --name lab012-c --user "$(id -u):$(id -g)" --userns host --network host --init \
  --cap-drop ALL --security-opt no-new-privileges -e HOME="$HOME" \
  -v "$repo:$repo:ro" -v "$here:$here:ro" -w / lab012:img python3 -I "$here/probe.py" "$repo"
echo "== (b) on this machine (the sandbox, systemd-run installed, no user manager), the system python3"
(cd / && /usr/bin/python3 -I "$here/probe.py" "$repo")
