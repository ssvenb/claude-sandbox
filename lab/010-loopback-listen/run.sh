#!/bin/sh
# ASM-10: a server in a host-networked container listening on 127.0.0.1:<port> is reachable from the
# host's loopback and not from a bridged container (rebuilds E3 d-e).
set -u
here=$(cd "$(dirname "$0")" && pwd); mkdir -p "$here/results"
img=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
uid=$(id -u); gid=$(id -g); port=18710; port2=18711
main() {
  echo "# $(date -u +%FT%TZ) docker $(docker version --format '{{.Server.Version}}') kernel $(uname -r)"
  docker rm -f lab010-web lab010-web-any >/dev/null 2>&1
  # the "web UI": host network, the A' flags, the user's uid, 127.0.0.1 only (WEB-02's default)
  docker run -d --name lab010-web --user $uid:$gid --userns host --network host --init --cap-drop ALL \
    --security-opt no-new-privileges $img python3 -m http.server $port --bind 127.0.0.1 >/dev/null
  # control: the same on 0.0.0.0 (as --bind HOST or oauth2-proxy's 0.0.0.0:4180 would)
  docker run -d --name lab010-web-any --user $uid:$gid --network host $img python3 -m http.server $port2 --bind 0.0.0.0 >/dev/null
  sleep 2
  gw=$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')
  echo "--- listening on 127.0.0.1:$port"
  python3 "$here/probe.py" "the host's loopback" http://127.0.0.1:$port/
  docker run --rm --user $uid:$gid --network host -v "$here:/e:ro" $img python3 /e/probe.py "another host-network container" http://127.0.0.1:$port/
  docker run --rm --user $uid:$gid -v "$here:/e:ro" --add-host host.docker.internal:host-gateway $img python3 /e/probe.py "bridged, host-gateway" http://host.docker.internal:$port/
  docker run --rm --user $uid:$gid -v "$here:/e:ro" $img python3 /e/probe.py "bridged, gateway $gw" http://$gw:$port/
  docker run --rm --user $uid:$gid -v "$here:/e:ro" $img python3 /e/probe.py "bridged, its own 127.0.0.1" http://127.0.0.1:$port/
  echo "--- control: listening on 0.0.0.0:$port2"
  python3 "$here/probe.py" "the host's loopback" http://127.0.0.1:$port2/
  docker run --rm --user $uid:$gid -v "$here:/e:ro" $img python3 /e/probe.py "bridged, gateway $gw" http://$gw:$port2/
  docker rm -f lab010-web lab010-web-any >/dev/null 2>&1
}
main 2>&1 | tee "$here/results/run.log"
