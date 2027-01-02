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
head2 "ping and IPv6: two addresses of the host that a container with a way out does reach"
PUB6=2001:db8::7; sudo ip addr add $PUB/32 dev lo; sudo ip -6 addr add $PUB6/128 dev lo; python3 -m http.server 18098 --bind :: -d "$WORK/pub" >/dev/null 2>&1 & SRV=$!
docker network create --ipv6 --subnet fd95::/64 --subnet $NET.8.0/24 "$P-plain" >/dev/null; docker run -d --name "$P-plainc" --network "$P-plain" --user 1000:1000 --cap-drop ALL -v "$HERE":/x:ro $IMG sleep infinity >/dev/null
docker run -d --name "$P-root" --network "$P-agent-a" --user 0 --cap-add NET_ADMIN --cap-add NET_RAW -v "$HERE":/x:ro $IMG sleep infinity >/dev/null
in_ root sh -c "ip route add default via $NET.3.2; ip -6 addr add fd95:1::9/64 dev eth0; ip -6 route add default dev eth0" 2>&1 | sed 's/^/  root prepares: /'
six() { docker exec "$P-$1" bash -c 't() { local w=$1; shift; "$@" >/dev/null 2>&1 && echo "    $w: ANSWERS" || echo "    $w: no"; }
  t "ping 127.0.0.1 (the program works)" python3 /x/ping.py 127.0.0.1 & t "ping the gateway" python3 /x/ping.py '$NET.3.2' & t "ping '$PUB'" python3 /x/ping.py '$PUB' & t "ping '$PUB6'" python3 /x/ping.py '$PUB6' & t "TCP over IPv6, ['$PUB6']:18098" nc -6 -z -w 2 '$PUB6' 18098 & wait' | sort; }
sleep 2; for c in "plainc:a container with a way out (the control)" "agent-a:a's agent" "root:on a's network as root with NET_ADMIN and NET_RAW, the gateway as its router"; do log "  ${c#*:}"; six ${c%%:*}; done
docker stop -t 0 "$P-gw" >/dev/null; for c in "agent-a:a's agent, the gateway stopped" "root:root there, the gateway stopped"; do log "  ${c#*:}"; six ${c%%:*}; done
kill $SRV; sudo ip addr del $PUB/32 dev lo; sudo ip -6 addr del $PUB6/128 dev lo
