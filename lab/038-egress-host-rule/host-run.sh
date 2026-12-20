#!/bin/sh
# 038 on a real host: root's nftables table in the host's own network namespace.
# Run as root, Docker Engine >= 28, nft, python3 and setpriv on the host:
#   sudo ./host-run.sh                     -> results/host-run.log
#   sudo RESTART_DOCKER=1 ./host-run.sh    -> also restarts the Docker service (systemctl) and re-checks
# Makes network cs-lab038-egress (10.238.0.0/24), container cs-lab038-eg and nft table
# inet cs_lab038, all removed at the end. INET/INET_PORT: the internet address to reach (1.1.1.1:443).
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG="$HERE/results/host-run.log"; mkdir -p "$HERE/results"; : > "$LOG"
PY=${PY:-python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc}
U=${PROBE_UID:-65534}; INET=${INET:-1.1.1.1}; INET_PORT=${INET_PORT:-443}
log() { echo "$*" | tee -a "$LOG"; }
cleanup() { nft delete table inet cs_lab038 2>/dev/null; docker rm -f cs-lab038-eg >/dev/null 2>&1; docker network rm cs-lab038-egress >/dev/null 2>&1; }
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
cleanup; trap cleanup EXIT
log "host: $(uname -r); Docker $(docker version --format '{{.Server.Version}}'); backend: $(docker info --format '{{json .FirewallBackend}}' 2>/dev/null)"
docker pull -q "$PY" >/dev/null 2>&1
docker network create --subnet 10.238.0.0/24 cs-lab038-egress >/dev/null
start() { docker start cs-lab038-eg >/dev/null 2>&1 || docker run -d --name cs-lab038-eg --network cs-lab038-egress -v "$HERE":/x:ro "$PY" python3 /x/srv.py 0.0.0.0/- >/dev/null
          docker exec -d cs-lab038-eg python3 /x/udp.py srv 7000; sleep 2
          A=$(docker inspect -f '{{(index .NetworkSettings.Networks "cs-lab038-egress").IPAddress}}' cs-lab038-eg); }
probe() {
  log "  [$1] host uid $U -> $A:8000 : $(setpriv --reuid $U --regid $U --clear-groups --inh-caps=-all --bounding-set=-all python3 "$HERE/cli.py" $A)"
  log "  [$1] host root -> $A:8000    : $(python3 "$HERE/cli.py" $A)"
  log "  [$1] host uid $U -> UDP $A:7000: $(setpriv --reuid $U --regid $U --clear-groups python3 "$HERE/udp.py" cli $A 7000)"
  log "  [$1] container -> internet $INET:$INET_PORT: $(docker exec -e PORT=$INET_PORT cs-lab038-eg python3 /x/cli.py $INET)"
}
start; probe "no rule"
sed 's/10\.38\.0\.0/10.238.0.0/; s/cs_egress_host/cs_lab038/' "$HERE/egress-host.nft" | nft -f -
probe "rule"
if [ "${RESTART_DOCKER:-0}" = 1 ]; then
  systemctl restart docker; sleep 3; start
  log "  table after the restart: $(nft list table inet cs_lab038 2>&1 | tr -s ' \n\t' ' ')"
  probe "rule, after systemctl restart docker"
fi
log "CONFIRMED if every host line FAILED under the rule and the internet line CONNECTED (with RESTART_DOCKER=1: also after the restart)."
