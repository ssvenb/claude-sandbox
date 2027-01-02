#!/bin/bash
# 095: on a real host (plain dockerd): another local user against the isolated networks. Needs: a user in the docker group, sudo, and a user `other`. on-vm.sh brings it there.
N=95; . "$(dirname "$0")/../agentgateway/stand.sh"; . "$STAND/own.sh"; head1 "095 a real host"
log "host: $(. /etc/os-release; echo $PRETTY_NAME), $(systemd-detect-virt), PID 1 is $(ps -o comm= -p 1), security: $(docker info -f '{{.SecurityOptions}}'), firewall $(docker info -f '{{.FirewallBackend.Driver}}' 2>/dev/null), userns for users: $(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null)"
ownall <<X
service 1 -- python3 -u /x/service.py
driver 2 -- sleep infinity
agent-a 3 -- python3 -u /opt/svc.py agent-a 8000
X
net out 9 ""; docker run -d --name "$P-open" --network "$P-out" --ip $NET.9.50 $IMG python3 /opt/svc.py open 8000 >/dev/null
ALIASES="--alias sandbox" gateway "${NETS[@]}" out; br() { echo "br-$(docker network inspect -f '{{.Id}}' "$P-$1" | cut -c1-12)"; }
OUT=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-out\").IPAddress}}" "$P-gw")
T="service=$NET.1.10:8000 agent-a=$NET.3.10:8000 gateway,-the-driver's-side=$NET.2.2:80 gateway,-its-way-out=$OUT:80 a-container-on-an-open-network-(control)=$NET.9.50:8000"; B="$(br driver) $(br service) $(br agent-a)"
docker exec -d "$P-driver" bash -c 'while :; do curl -s -o /dev/null -H "x-secret: SECRET-IN-TRANSIT" http://sandbox/list; sleep .2; done'
head2 "another local user ($(id other))"; sudo -u other env GWPID=$(docker inspect -f '{{.State.Pid}}' "$P-gw") python3 "$HERE/probe.py" $T -- $B
head2 "the control: root"; sudo python3 "$HERE/probe.py" $T -- $B
log "the driver's calls meanwhile: $(docker logs "$P-service" 2>&1 | grep -c "'driver'") answered, as anybody else: $(docker logs "$P-service" 2>&1 | grep ' op ' | grep -vc "'driver'")"
head2 "the host's own addresses, through the gateway's way to the open internet, from a's agent"
PUB=198.51.100.7; PRIV=$(ip -4 route get 1.1.1.1 | grep -o 'src [0-9.]*' | cut -d' ' -f2); sudo ip addr add $PUB/32 dev lo; python3 -m http.server 18099 --bind 0.0.0.0 -d "$WORK/pub" >/dev/null 2>&1 & SRV=$!; mkdir -p "$WORK/pub"; sleep 1
own_() { for a in "$PRIV, the host's private address" "$NET.9.1, its address on the gateway's way out" "$PUB, a public address of the host's"; do log "  $a: $(in_ agent-a curl -s -m 3 -o /dev/null -w '%{http_code}' -x http://gateway:3080 http://${a%%,*}:18099/)"; done; log "  example.com (control): $(in_ agent-a curl -s -m 5 -o /dev/null -w '%{http_code}' -x http://gateway:3080 http://example.com/)"; }
again() { docker rm -f "$P-gw" >/dev/null; export GWARGS="-e AGENTGATEWAY_DYNAMIC_BACKEND_BLOCKED_CIDRS=$1"; gateway "${NETS[@]}" out; log "$2"; own_; }
RANGES=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10
log "nothing blocked (the release's default)"; own_; again $RANGES "the private ranges blocked"; again $RANGES,$PUB/32 "the host's public address blocked too"
kill $SRV; sudo ip addr del $PUB/32 dev lo
