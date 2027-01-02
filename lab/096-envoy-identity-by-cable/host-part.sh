#!/bin/bash
# 096 on a real host: x in a plain AND a Sysbox container; another local user against the cables and Envoy's way out.
# THE ONE COMMAND to repeat it on a real machine (Docker 28+, Sysbox, a user `other` not in the docker group, sudo):
#     cd lab/096-envoy-identity-by-cable && ./host-part.sh
# on-host.sh brings it to the sandbox's VM. Writes results/host-<part>.log.
set -u; cd "$(dirname "$0")"; export OUTPUT=host; WHICH=${1:-all}
if [ "$WHICH" = all ] || [ "$WHICH" = containers ]; then
  R=()
  for k in plain sysbox; do for p in attack open; do ./part.sh $p $k; R+=("$p/$k:$?"); done; done
  ./part.sh reuse plain; R+=("reuse:$?"); echo "PARTS: ${R[*]}"
fi
[ "$WHICH" = containers ] && exit 0

# Another local user of the host, and root as the control: can they reach a cable, or Envoy on its way out?
N=96; . ./up.sh; LOG=$PWD/results/host-otheruser.log; : > "$LOG"
fresh; head1 "096 another local user against the cables and Envoy's way out"
networks; services; client y y=$Y.3 plain; files; envoy $CABLES
ok() { [ "$(docker exec "$P-y" curl -s -m 2 -o /dev/null -w '%{http_code}' -H 'Host: private' "http://$NET.$Y.2/secret" 2>/dev/null)" = 200 ]; }; until_ 10 ok
OUTIP=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-out\").IPAddress}}" "$P-envoy")
ADDRS="x's-cable-gateway=$NET.$X.2 y's-cable-gateway=$NET.$Y.2 trusted-side=$NET.$T.2 private-service=$NET.$T.11 envoy-way-out=$OUTIP"
probe() { # $1 = a command prefix (sudo, or sudo -u other). Each attempt bounded by `timeout 3`.
  local a name ip
  for a in $ADDRS; do name=${a%%=*}; ip=${a#*=}
    log "  $1 -> $name ($ip): HTTP $($1 timeout 3 curl -s -m 2 -o /dev/null -w '%{http_code}' -H 'Host: private' http://$ip/secret 2>&1 | tr -d '\n' | cut -c1-24), raw $($1 timeout 3 bash -c "exec 3<>/dev/tcp/$ip/5432 && head -c 12 <&3" 2>&1 | tr -d '\0\n' | cut -c1-24 || echo no)"
  done; }
head2 "the host's bridges for the cables (only root of the host sees these addresses; the cables are internal)"
log "  cables' bridges on the host: $(ip -o -4 addr show | grep -oE "$NET\.[0-9]+\.1/28 " | tr '\n' ' ' || echo none); out bridge carries $OUTIP's gateway"
head2 "another local user ($(id other 2>/dev/null | cut -d' ' -f1 || echo 'no user other')), not in the docker group"; probe "sudo -u other"
BR=br-$(docker network inspect -f '{{.Id}}' "$P-y" | cut -c1-12)
head2 "that user tries to add a route to y's cable over its bridge first"
log "  $(sudo -u other ip route add $NET.$Y.0/28 dev $BR 2>&1 | head -1 || true)"; probe "sudo -u other"
head2 "the control: root of the host"; probe "sudo"
head2 "root of the host, after it adds a route to y's cable over the bridge"
log "  $(sudo ip route add $NET.$Y.0/28 dev $BR 2>&1 | head -1 || echo added)"; probe "sudo"; sudo ip route del $NET.$Y.0/28 dev $BR 2>/dev/null || true
