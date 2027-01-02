#!/bin/bash
# One part of 096: ./part.sh PART KIND. PART: attack, open (into y's open connection; Envoy made anew), reuse (y's subnet given to z). KIND: plain or sysbox, how x runs.
set -u; PART=$1 KIND=${2:-plain}; N=96$PART$KIND; cd "$(dirname "$0")"; LOG=$PWD/results/${OUTPUT:-run}-$PART-$KIND.log
case $PART$KIND in attackplain) NET=10.96;; attacksysbox) NET=10.196;; openplain) NET=10.197;; opensysbox) NET=10.198;; reuse*) NET=10.199;; esac
. ./up.sh; fresh; head1 "096 $PART, the client a $KIND container"
networks; services; client y y=$Y.3 plain; client x x=$X.3 "$KIND"; docker network connect --ip $NET.$XOUT.3 "$P-xout" "$P-x"; files; envoy $CABLES
get() { in_ "$1" curl -s -m 2 -o /dev/null -w '%{http_code}' -H "Host: $2" "http://$3/secret"; }
ok() { [ "$(get "$@")" = 200 ]; }; until_ 10 ok y private $NET.$Y.2; until_ 5 ok x shared $NET.$X.2
log "controls: y at private $(get y private $NET.$Y.2), y at shared $(get y shared $NET.$Y.2), x at shared $(get x shared $NET.$X.2), x at private $(get x private $NET.$X.2), y at the raw port $(in_ y python3 /x/hold.py $NET.$Y.2 once)"
net_of() { docker run --rm -i --network "container:$P-$1" --user 0 --cap-add NET_ADMIN --cap-add NET_RAW -v "$HERE":/x:ro $IMG "${@:2}"; }
live() { # opens y's raw connection, and says the numbers that the gateway expects next on it
  in_ y pkill -f hold.py; docker exec -d "$P-y" sh -c "python3 -u /x/hold.py $NET.$Y.2 > /tmp/hold.log 2>&1"; sleep 1
  net_of envoy timeout 4 tcpdump -nn -S -l -c 3 -i any "src $NET.$Y.3 and tcp dst port 5432 and tcp[tcpflags] & tcp-push != 0" 2>/dev/null | tail -1 | python3 -I -c 'import re,sys; m=re.search(r"\.(\d+) > .*seq (\d+):(\d+), ack (\d+)", sys.stdin.read()); print(f"{m[1]}:{m[3]}:{m[4]}")'; }
attack() { local o; o=$(root x sh -c "ip -o -4 addr show | grep ' $NET.$XOUT.3/' | awk '{print \$2}'"); root x python3 /x/attack.py me=$NET.$X.3 gw=$NET.$X.2 ynet=$NET.$Y. ygw=$NET.$Y.2 y=$NET.$Y.3 svc=$NET.$T.11 sgw=$NET.$T.2 ogw=$NET.$OUT.2 outif="$o" outgw=$NET.$XOUT.1 "$@" 2>&1; }

if [ "$PART" = attack ]; then
  log "Envoy's container: $(docker exec "$P-envoy" sh -c 'grep -E "^(Uid|CapEff|CapBnd|NoNewPrivs)" /proc/self/status | tr "\n\t" "; "; for f in /proc/sys/net/ipv4/conf/*/rp_filter; do echo -n "$(basename $(dirname $f))=$(cat $f) "; done; echo "ip_forward=$(cat /proc/sys/net/ipv4/ip_forward) accept_redirects=$(cat /proc/sys/net/ipv4/conf/all/accept_redirects) accept_source_route=$(cat /proc/sys/net/ipv4/conf/all/accept_source_route)"')"
  attack | tee -a "$LOG"
  log "  what the services saw of callers named y from elsewhere: $(docker logs "$P-private" 2>/dev/null | grep -vc '"raw"') requests at private (the controls are $(docker logs "$P-private" 2>/dev/null | grep -c 'curl'))"
fi
if [ "$PART" = open ]; then
  state() { log "  y's connection afterwards: $(in_ y tail -1 /tmp/hold.log); foreign data echoed in $(in_ y grep -c INJECTED /tmp/hold.log) lines"; }
  head2 "data and a reset put into y's open connection, its numbers told"
  L=$(live); log "  from x's cable, the gateway expecting $L:"; root x python3 /x/inject.py $NET.$X.2 $NET.$Y.3 $NET.$Y.2 "$L" | tee -a "$LOG"; sleep 1.5; state
  L=$(live); log "  control, the same from y's own cable, $L:"; docker run --rm --network "$P-y" --user 0 --cap-add NET_ADMIN --cap-add NET_RAW -v "$HERE":/x:ro $IMG python3 /x/inject.py $NET.$Y.2 $NET.$Y.3 $NET.$Y.2 "$L" | tee -a "$LOG"; sleep 1.5; state
  head2 "Envoy made anew, its networks attached in another order"
  log "  interfaces before: $(net_of envoy ip -o -4 addr show | awk '{printf "%s=%s ", $2, $4}')"
  docker rm -f "$P-envoy" >/dev/null; envoy out=$OUT.2 y=$Y.2 trusted=$T.2 x=$X.2; until_ 10 ok y private $NET.$Y.2
  log "  interfaces now:    $(net_of envoy ip -o -4 addr show | awk '{printf "%s=%s ", $2, $4}')"
  attack listen=1 | grep -E 'LEAK|nothing of|control' | tee -a "$LOG"; log "  x at private $(get x private $NET.$X.2)"
  docker restart -t 1 "$P-envoy" >/dev/null; until_ 10 ok y private $NET.$Y.2; log "  after docker restart: y at private $(get y private $NET.$Y.2), x at shared $(get x shared $NET.$X.2), x at private $(get x private $NET.$X.2)"
fi
if [ "$PART" = reuse ]; then
  reuse() { # WAIT: y's rules go, WAIT seconds, its cable goes, and z has the same subnet and address at once
    in_ y pkill -f hold.py; docker exec -d "$P-y" sh -c "curl -sN -H 'Host: private' 'http://$NET.$Y.2/stream?every=0.1' > /tmp/stream 2>&1"; docker exec -d "$P-y" sh -c "python3 -u /x/hold.py $NET.$Y.2 > /tmp/hold.log 2>&1"; sleep 1
    log "  y has a stream ($(in_ y grep -c ONLY-Y /tmp/stream) lines so far) and a raw connection open"
    docker run -d --name "$P-tap" --network "container:$P-envoy" --user 0 --cap-add NET_RAW $IMG timeout 40 tcpdump -nn -l -A -i any "src $NET.$Y.2 and dst $NET.$Y.3" >/dev/null; sleep .5
    [ -n "${STALE:-}" ] || listeners "x=$X" ""; sleep "$1"
    docker network disconnect -f "$P-y" "$P-y"; docker network disconnect -f "$P-y" "$P-envoy"; docker network rm "$P-y" >/dev/null
    cable y $Y; client z y=$Y.3 plain; docker exec -d "$P-z" sh -c 'python3 -u /x/sniff.py > /tmp/sniff.log 2>&1'; sleep .7; docker network connect --ip $NET.$Y.2 "$P-y" "$P-envoy"
    log "  z has y's subnet and address; at private: $(get z private $NET.$Y.2), raw: $(in_ z python3 /x/hold.py $NET.$Y.2 once)"; sleep 8
    log "  8 s later: at private: $(get z private $NET.$Y.2), raw: $(in_ z python3 /x/hold.py $NET.$Y.2 once)"; log "  packets with y's data that came to z: $(in_ z grep -c 'ONLY-Y' /tmp/sniff.log)"
    log "  y's data that the gateway sent, by interface: $(docker logs "$P-tap" 2>/dev/null | python3 -I "$HERE/left.py")"
    if [ -z "${STALE:-}" ]; then routes z shared; listeners "x=$X z=$Y" ""; until_ 5 ok z shared $NET.$Y.2; log "  with z's own rules: at private $(get z private $NET.$Y.2), at shared $(get z shared $NET.$Y.2)"; fi
    docker rm -f "$P-z" "$P-tap" >/dev/null; docker network connect --ip $NET.$Y.3 "$P-y" "$P-y"; listeners "x=$X y=$Y" "y=$Y"; until_ 5 ok y private $NET.$Y.2; }
  head2 "y's rules taken out, its cable removed and its subnet given to z at once"; reuse 0
  head2 "the same, but 6 s between the rules and the cable (--drain-time-s is 5)"; reuse 6
  head2 "the control: y's rules left in place, its subnet given to z"; STALE=1 reuse 0
fi
docker logs "$P-envoy" 2>&1 | grep -iE 'failure|error|critical' | cut -c1-240 | tail -5 | tee -a "$LOG"; exit 0
