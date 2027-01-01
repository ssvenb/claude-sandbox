# Sourced by each experiment's run.sh, after N=<its number>: the stand-ins on Docker and the gateway. Names and subnets have N in them, so that experiments can
# run beside each other. Everything is removed at the end (KEEP=1 leaves it).
set -u
HERE=$(cd "$(dirname "$0")" && pwd); STAND=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
GWIMG=cr.agentgateway.dev/agentgateway:v1.9.0@sha256:0901adf21d6f3826ecefb63724e1501704815eb7e60fd09e9382200624f10673
IMG=lab-agw-session:3; P=agw$N; NET=10.$N; LOG=${LOG:-$HERE/results/run.log}; mkdir -p "$HERE/results"; : > "$LOG"
WORK=$(mktemp -d); mkdir "$WORK/c"; chmod 755 "$WORK" "$WORK/c"     # $WORK/c is the gateway's directory: config.yaml, certificates, tokens
ISO="--internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated -o com.docker.network.bridge.gateway_mode_ipv6=isolated"
down() { docker ps -aq --filter "name=^$P-" | xargs -r docker rm -f >/dev/null 2>&1; docker network ls -q --filter "name=^$P-" | xargs -r docker network rm >/dev/null 2>&1; }
finish() { [ -n "${KEEP:-}" ] && { echo "kept: $WORK"; return; }; down; docker run --rm -v "$WORK":/w --user 0 $IMG sh -c 'rm -rf /w/*' >/dev/null 2>&1; rm -rf "$WORK"; }
trap finish EXIT; down
exec > >(tee -a "$LOG") 2>&1
log() { echo "$*"; }; head2() { echo; echo "== $*"; }
now() { date +%s%3N; }
docker image inspect $IMG >/dev/null 2>&1 || docker build -q -t $IMG -f "$STAND/Dockerfile.session" "$STAND" >/dev/null
net() { docker network create --subnet "$NET.$2.0/24" --ip-range "$NET.$2.128/25" ${3-$ISO} "$P-$1" >/dev/null; }       # net NAME OCTET [OPTIONS]: a network, isolated unless OPTIONS says else
session() { docker run -d --name "$P-$1" --hostname "$1" --network "$P-$1" --ip "$NET.$2.10" --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges ${3:-} \
  -v "$WORK/pub":/ca:ro -e HOME=/tmp -e SSL_CERT_FILE=/ca/bundle.pem -e GIT_SSL_CAINFO=/ca/bundle.pem -e NODE_EXTRA_CA_CERTS=/ca/ca.pem $IMG sleep infinity >/dev/null; }
service() { docker run -d --name "$P-$1" --hostname "$1" --network "$P-$2" $IMG python3 -u /opt/svc.py "$1" "$3" >/dev/null; }    # service NAME NETWORK PORT
in_() { local c=$1; shift; docker exec "$P-$c" "$@"; }
ca() { mkdir -p "$WORK/pub"; openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 30 -subj "/CN=lab gateway CA" -addext "keyUsage=critical,keyCertSign,cRLSign" -keyout "$WORK/c/ca.key" -out "$WORK/pub/ca.pem" 2>/dev/null
  cp "$WORK/pub/ca.pem" "$WORK/c/ca.pem"; docker run --rm $IMG cat /etc/ssl/certs/ca-certificates.crt | cat - "$WORK/pub/ca.pem" > "$WORK/pub/bundle.pem"; chmod 644 "$WORK"/c/* "$WORK"/pub/*; }
gateway() { # gateway NETWORK[:OCTET]...: the gateway on each network, as .2 there where OCTET is given, started once it is on all
  sed "s/@NET@/$NET/g" "$HERE/config.yaml" > "$WORK/c/config.yaml"; chmod 644 "$WORK"/c/*
  docker create --name "$P-gw" --sysctl net.ipv4.ip_forward=${FORWARD:-0} ${GWARGS:-} -v "$WORK/c":/c:ro $GWIMG -f /c/config.yaml >/dev/null; docker network disconnect bridge "$P-gw"
  for n in "$@"; do docker network connect --alias gateway ${ALIASES:-} $([ "$n" != "${n#*:}" ] && echo "--ip $NET.${n#*:}.2") "$P-${n%:*}" "$P-gw"; done
  docker start "$P-gw" >/dev/null; for _ in $(seq 50); do docker logs "$P-gw" 2>&1 | grep -q "started bind" && return; sleep .1; done; log "the gateway did not start:"; docker logs "$P-gw" 2>&1 | tail -5; exit 1; }
config() { sed "s/@NET@/$NET/g" "$1" > "$WORK/c/.new"; chmod 644 "$WORK/c/.new"; mv "$WORK/c/.new" "$WORK/c/config.yaml"; }   # replaced in one step
head1() { log "$* — agentgateway $(docker run --rm $GWIMG --version | sed -n 's/.*"version": "\(.*\)".*/\1/p') ${GWIMG#*@}, docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r), $(date -u +%FT%TZ)"; log "config.yaml: $(grep -vcE '^\s*(#|$)' "$HERE/config.yaml") lines without comments"; }
