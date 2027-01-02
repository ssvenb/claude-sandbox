# The stand of the Envoy experiments, sourced by each run.sh: networks as our Docker broker makes them (src/broker/sandbox_api.py,
# network_body: /28, internal, no IPv6, both gateway modes isolated), one Envoy, stand-in services and clients.
# An experiment sets N (its number): all its names begin with csl<N>-, all its addresses with 10.<N>.
ENVOY=envoyproxy/envoy:v1.40.2@sha256:8de97e654644827d62afdbf7e1d3dc9fee01a8690d410dd1c63a30dc6b6cecbb
IMG=lab-envoy-stand:1; STAND=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); HERE=$(cd "$(dirname "$0")" && pwd)
P=csl$N; NET=${NET:-10.$N}; WORK=${WORK:-/tmp/$P}; CONF=$WORK/conf
LOG=${LOG:-$HERE/results/run.log}; mkdir -p "$(dirname "$LOG")"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
head1() { log "=== $* ($(date -u +%FT%TZ), kernel $(uname -r), Docker $(docker version -f '{{.Server.Version}}'), $(docker info -f '{{with .FirewallBackend}}{{.Driver}}{{end}}'), Envoy ${ENVOY#*:})"; }
head2() { log ""; log "--- $*"; }
image() { docker image inspect $IMG >/dev/null 2>&1 || docker build -q -t $IMG "$STAND" >/dev/null; docker image inspect "$ENVOY" >/dev/null 2>&1 || docker pull -q "$ENVOY" >/dev/null; }
clean() { local c n; c=$(docker ps -aq --filter "name=^/?$P-"); [ -z "$c" ] || docker rm -f $c >/dev/null; n=$(docker network ls -q --filter "name=^$P-"); [ -z "$n" ] || docker network rm $n >/dev/null; rm -rf "$WORK"; }
fresh() { image; clean; mkdir -p "$CONF"; chmod 755 "$WORK" "$CONF"; [ -n "${KEEP:-}" ] || trap clean EXIT; }
ISO="-o com.docker.network.bridge.gateway_mode_ipv4=isolated -o com.docker.network.bridge.gateway_mode_ipv6=isolated"
cable() { docker network create --internal --ipv6=false $ISO --subnet "$NET.$2.0/28" "$P-$1" >/dev/null; }   # cable NAME K: 10.N.K.0/28
outbound() { docker network create --ipv6=false --subnet "$NET.$2.0/28" "$P-$1" >/dev/null; }
# An ordinary container of ours (SEC-110): a user, no capability and no way to one, a read-only root, strict rp_filter, no forwarding (SEC-107).
OURS="--user 1000:1000 --cap-drop ALL --security-opt no-new-privileges --read-only --tmpfs /tmp --sysctl net.ipv4.ip_forward=0 --sysctl net.ipv4.conf.all.rp_filter=1 --sysctl net.ipv4.conf.default.rp_filter=1"
service() { local name=$1 net=$2 ip=$3; shift 3; docker run -d --name "$P-$name" --network "$P-$net" --ip "$NET.$ip" --network-alias "$name" $OURS -e NAME="$name" -v "$STAND":/s:ro "$@" $IMG python3 -u /s/svc.py >/dev/null; }
# envoy NET=K.H ...: Envoy, on each of these networks at this address; its files are $CONF, mounted read-only as a directory.
envoy() {
  local first=$1 n; shift
  docker create --name "$P-envoy" --network "$P-${first%%=*}" --ip "$NET.${first#*=}" $OURS ${ENVOY_ARGS:-} -v "$CONF":/etc/envoy/conf:ro \
    "$ENVOY" -c /etc/envoy/conf/bootstrap.yaml --concurrency "${WORKERS:-2}" --drain-time-s "${DRAIN:-5}" --log-level "${LEVEL:-warning}" >/dev/null
  for n in "$@"; do docker network connect --ip "$NET.${n#*=}" "$P-${n%%=*}" "$P-envoy"; done
  docker start "$P-envoy" >/dev/null
}
# put FILE: what comes on standard input becomes $CONF/FILE in one step (a rename), as GATE-02 has it.
put() { cat > "$CONF/.$1.new"; chmod 644 "$CONF/.$1.new"; mv "$CONF/.$1.new" "$CONF/$1"; }
in_() { local c=$1; shift; docker exec "$P-$c" "$@"; }
# until SECONDS COMMAND...: waits until it succeeds; ends the whole run where it does not, as nothing after it would say anything.
until_() { local n=$(($1 * 5)); shift; while ! "$@" >/dev/null 2>&1; do n=$((n - 1)); [ $n -gt 0 ] || { log "GIVEN UP, a control does not work: $*"; docker logs "$P-envoy" 2>&1 | cut -c1-900 | tail -4; exit 1; }; sleep .2; done; }
