#!/bin/sh
# 037 on a real host: turns IPv6 on for new networks in the host's Docker daemon (default-network-opts),
# probes in the host's own namespace, then restores daemon.json. Restarting Docker stops containers
# that have no restart policy, so it runs only when asked to:
#   sudo I_MAY_RESTART_DOCKER=1 ./host-run.sh          -> results/host-run.log
# Needs root, Docker Engine >= 28, python3, setpriv. RESTART_CMD (default "systemctl restart docker")
# restarts the daemon. Makes networks cs-lab037-* (10.237.1-3.0/24, IPv6 /64s from Docker's default
# ULA pool) and containers cs-lab037-*, all removed at the end; daemon.json is put back as it was.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG="$HERE/results/host-run.log"; mkdir -p "$HERE/results"; : > "$LOG"
PY=${PY:-python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc}
U=${PROBE_UID:-65534}; RESTART_CMD=${RESTART_CMD:-systemctl restart docker}
DJ=/etc/docker/daemon.json; BK=/etc/docker/daemon.json.cs-lab037
log() { echo "$*" | tee -a "$LOG"; }
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
[ "${I_MAY_RESTART_DOCKER:-0}" = 1 ] || { echo "this restarts Docker twice: set I_MAY_RESTART_DOCKER=1"; exit 1; }
NETS="iso4-v6inherited iso4-v6off iso46-v6inherited"
wait_docker() { for i in $(seq 60); do docker info >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }
cleanup() {
  for n in $NETS; do docker rm -f cs-lab037-$n >/dev/null 2>&1; docker network rm cs-lab037-$n >/dev/null 2>&1; done
  if [ -e "$BK" ]; then mv "$BK" "$DJ"; else rm -f "$DJ"; fi
  [ -e "$DJ.cs-lab037-none" ] && rm -f "$DJ" "$DJ.cs-lab037-none"
  sh -c "$RESTART_CMD"; wait_docker
}
# keep the original (or remember there was none), then merge the default
if [ -e "$DJ" ]; then cp -p "$DJ" "$BK"; else mkdir -p /etc/docker; : > "$DJ.cs-lab037-none"; fi
trap cleanup EXIT
python3 - "$DJ" <<'PY'
import json, os, sys
p = sys.argv[1]
d = json.load(open(p)) if os.path.exists(p) and os.path.getsize(p) else {}
d.setdefault("default-network-opts", {}).setdefault("bridge", {})["com.docker.network.enable_ipv6"] = "true"
json.dump(d, open(p, "w"), indent=2)
PY
log "daemon.json for the run: $(tr -d '\n ' < "$DJ")"
sh -c "$RESTART_CMD"; wait_docker || { log "Docker did not come back"; exit 1; }
log "host: $(uname -r); Docker $(docker version --format '{{.Server.Version}}'); backend: $(docker info --format '{{json .FirewallBackend}}' 2>/dev/null)"
docker pull -q "$PY" >/dev/null 2>&1
I4="-o com.docker.network.bridge.gateway_mode_ipv4=isolated"; I6="-o com.docker.network.bridge.gateway_mode_ipv6=isolated"
i=0
for n in $NETS; do
  i=$((i+1))
  case $n in iso4-v6inherited) o="--internal $I4";; iso4-v6off) o="--internal $I4 --ipv6=false";; iso46-v6inherited) o="--internal $I4 $I6";; esac
  if ! out=$(docker network create $o --subnet 10.237.$i.0/24 cs-lab037-$n 2>&1); then log "[$n] create failed: $out"; continue; fi
  docker run -d --name cs-lab037-$n --network cs-lab037-$n --user 1000 --cap-drop ALL -v "$HERE":/x:ro "$PY" python3 /x/srv.py ::/- >/dev/null
  sleep 2
  id=$(docker network inspect -f '{{.Id}}' cs-lab037-$n | cut -c1-12)
  v4=$(docker inspect -f "{{(index .NetworkSettings.Networks \"cs-lab037-$n\").IPAddress}}" cs-lab037-$n)
  v6=$(docker inspect -f "{{(index .NetworkSettings.Networks \"cs-lab037-$n\").GlobalIPv6Address}}" cs-lab037-$n)
  ll=$(docker exec cs-lab037-$n ip -6 -o addr show dev eth0 scope link 2>/dev/null | awk '{print $4}' | cut -d/ -f1)
  P="setpriv --reuid $U --regid $U --clear-groups --inh-caps=-all --bounding-set=-all python3 $HERE/cli.py"
  log "[$n] opts: $o; EnableIPv6=$(docker network inspect -f '{{.EnableIPv6}}' cs-lab037-$n)"
  log "  host bridge: $(ip -br addr show dev br-$id | tr -s ' ')"
  log "  host uid $U -> v4 $v4: $($P $v4)"
  case "$v6" in ""|"invalid IP") ;; *) log "  host uid $U -> v6 $v6: $($P $v6)";; esac
  [ -n "$ll" ] && log "  host uid $U -> link-local $ll: $($P $ll%br-$id)"
done
log "CONFIRMED if every host line of iso4-v6off and iso46-v6inherited FAILED (iso4-v6inherited is the losing case: expected open over IPv6)."
