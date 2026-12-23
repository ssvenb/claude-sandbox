#!/bin/sh
# 029 on a real host: decides ASM-29 where this sandbox cannot (it has no br_netfilter).
# Run as root on the host, with Docker Engine >= 28 and network access to pull python:3.12-alpine:
#   sudo modprobe br_netfilter        # the host prerequisite install-host.sh would check
#   sudo ./host-run.sh                # writes results/host-run.log; removes everything it made
# It makes one network (cs-lab029-egress, 10.229.0.0/24, enable_icc=false) and three containers
# (cs-lab029-*, one of them with NET_ADMIN), all removed at the end.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG="$HERE/results/host-run.log"; mkdir -p "$HERE/results"; : > "$LOG"
PY=${PY:-python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc}
INET=${INET:-1.1.1.1}; INET_PORT=${INET_PORT:-443}
log() { echo "$*" | tee -a "$LOG"; }
cleanup() { docker rm -f cs-lab029-ca cs-lab029-cb cs-lab029-cn >/dev/null 2>&1; docker network rm cs-lab029-egress >/dev/null 2>&1; }
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
cleanup; trap cleanup EXIT
log "host: $(uname -r); Docker $(docker version --format '{{.Server.Version}}'); backend: $(docker info --format '{{json .FirewallBackend}}' 2>/dev/null)"
log "br_netfilter: $(grep -w br_netfilter /proc/modules || echo 'NOT loaded')"
log "bridge-nf-call-iptables: $(cat /proc/sys/net/bridge/bridge-nf-call-iptables 2>&1)"
docker pull -q "$PY" >/dev/null
if ! out=$(docker network create -o com.docker.network.bridge.enable_icc=false --subnet 10.229.0.0/24 cs-lab029-egress 2>&1); then
  log "create with enable_icc=false FAILED: $out"; exit 1; fi
for c in ca cb; do docker run -d --name cs-lab029-$c --network cs-lab029-egress -v "$HERE":/x:ro "$PY" python3 /x/srv.py 0.0.0.0/- >/dev/null; done
docker run -d --name cs-lab029-cn --network cs-lab029-egress --cap-add NET_ADMIN -v "$HERE":/x:ro "$PY" sleep 600 >/dev/null
sleep 2
gw=$(docker network inspect -f '{{range .IPAM.Config}}{{.Gateway}}{{end}}' cs-lab029-egress); gw=${gw:-10.229.0.1}
a=$(docker inspect -f '{{(index .NetworkSettings.Networks "cs-lab029-egress").IPAddress}}' cs-lab029-ca)
b=$(docker inspect -f '{{(index .NetworkSettings.Networks "cs-lab029-egress").IPAddress}}' cs-lab029-cb)
log "b -> a ($a): $(docker exec cs-lab029-cb python3 /x/cli.py $a)"
log "a -> b ($b): $(docker exec cs-lab029-ca python3 /x/cli.py $b)"
log "NET_ADMIN member, route $a/32 via gateway $gw -> a: $(docker exec cs-lab029-cn sh -c "ip route replace $a/32 via $gw && python3 /x/cli.py $a")"
log "a -> internet $INET:$INET_PORT: $(docker exec -e PORT=$INET_PORT cs-lab029-ca python3 /x/cli.py $INET)"
log "b -> internet $INET:$INET_PORT: $(docker exec -e PORT=$INET_PORT cs-lab029-cb python3 /x/cli.py $INET)"
log "CONFIRMED if 'b -> a', 'a -> b' and the NET_ADMIN line FAILED and both internet lines CONNECTED; REFUTED otherwise."
