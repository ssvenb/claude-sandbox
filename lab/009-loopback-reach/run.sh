#!/bin/sh
# ASM-09: a container on host networking reaches an agent container's port published on 127.0.0.1;
# a bridged one, with or without host.docker.internal:host-gateway, does not (rebuilds E3 a-c).
set -u
here=$(cd "$(dirname "$0")" && pwd); mkdir -p "$here/results"
img=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
uid=$(id -u); gid=$(id -g)
main() {
  echo "# $(date -u +%FT%TZ) docker $(docker version --format '{{.Server.Version}}') kernel $(uname -r)"
  docker rm -f lab009-agent >/dev/null 2>&1
  # the agent container publishes its port on the host's 127.0.0.1, as sandbox_api's PORT host_ip default
  docker run -d --name lab009-agent -p 127.0.0.1::8000 $img python3 -m http.server 8000 >/dev/null
  sleep 2
  port=$(docker port lab009-agent 8000/tcp | head -1 | sed 's/.*://')
  echo "agent's port published on 127.0.0.1:$port ($(docker port lab009-agent 8000/tcp | tr '\n' ' '))"
  p() { docker run --rm --user $uid:$gid -v "$here:/e:ro" "$@"; }
  python3 "$here/probe.py" "the host itself" http://127.0.0.1:$port/
  p --network host $img python3 /e/probe.py "host network" http://127.0.0.1:$port/
  p --network host --init --cap-drop ALL --security-opt no-new-privileges --userns host $img python3 /e/probe.py "host network, A' flags" http://127.0.0.1:$port/
  p $img python3 /e/probe.py "bridge, 127.0.0.1" http://127.0.0.1:$port/
  p --add-host host.docker.internal:host-gateway $img python3 /e/probe.py "bridge + host-gateway" http://host.docker.internal:$port/
  gw=$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')
  p $img python3 /e/probe.py "bridge, the bridge gateway $gw" http://$gw:$port/
  docker rm -f lab009-agent >/dev/null 2>&1
}
main 2>&1 | tee "$here/results/run.log"
