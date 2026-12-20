#!/bin/sh
# 025 on a real host: the same probes in the host's own network namespace (run.sh uses stand-in hosts).
# Run as root (it switches to an unprivileged uid for the probes), Docker Engine >= 28, python3 and
# setpriv (util-linux) on the host:   sudo ./host-run.sh      -> results/host-run.log
# Makes networks cs-lab025-{plain,internal,isolated} (10.225.1-3.0/24) and containers cs-lab025-*,
# all removed at the end. PROBE_UID (default 65534, nobody) is the other local user.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG="$HERE/results/host-run.log"; mkdir -p "$HERE/results"; : > "$LOG"
PY=${PY:-python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc}
U=${PROBE_UID:-65534}
log() { echo "$*" | tee -a "$LOG"; }
cleanup() { for n in plain internal isolated; do docker rm -f cs-lab025-$n >/dev/null 2>&1; docker network rm cs-lab025-$n >/dev/null 2>&1; done; }
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
cleanup; trap cleanup EXIT
log "host: $(uname -r); Docker $(docker version --format '{{.Server.Version}}'); backend: $(docker info --format '{{json .FirewallBackend}}' 2>/dev/null)"
docker pull -q "$PY" >/dev/null 2>&1
i=0
for n in plain internal isolated; do
  i=$((i+1)); o=""; [ $n = internal ] && o="--internal"; [ $n = isolated ] && o="--internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated"
  docker network create $o --subnet 10.225.$i.0/24 cs-lab025-$n >/dev/null
  docker run -d --name cs-lab025-$n --network cs-lab025-$n --user 1000 --cap-drop ALL -v "$HERE":/x:ro "$PY" python3 /x/srv.py ::/- >/dev/null
  sleep 2
  id=$(docker network inspect -f '{{.Id}}' cs-lab025-$n | cut -c1-12)
  ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"cs-lab025-$n\").IPAddress}}" cs-lab025-$n)
  log "[$n] host bridge: $(ip -br addr show dev br-$id | tr -s ' ')"
  log "  host uid $U -> $ip: $(setpriv --reuid $U --regid $U --clear-groups --inh-caps=-all --bounding-set=-all python3 "$HERE/cli.py" $ip)"
  log "  container on $n -> $ip: $(docker run --rm --network cs-lab025-$n -v "$HERE":/x:ro "$PY" python3 /x/cli.py $ip)"
done
log "CONFIRMED if uid $U CONNECTED on plain and internal and FAILED on isolated, and the container on isolated CONNECTED."
