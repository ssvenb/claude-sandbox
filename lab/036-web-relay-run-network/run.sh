#!/bin/sh
# 036 / ASM-36: the web server, in its container on `front` (published on 127.0.0.1:8787) and
# connected at run time as a client to run R's isolated internal network sib-R, relays HTTP and a
# WebSocket to a demo on sib-R by its address (no port published); an agent container on sib-R
# (also with NET_ADMIN and a route to front's subnet) reaches no listener of the web server.
# Compared: the web server listening on 0.0.0.0 (losing) and bound to the front interface.
# Engine 29.10.2, iptables and nftables backends. Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
ISO="-o com.docker.network.bridge.gateway_mode_ipv4=isolated"
stand_build
docker build -q -t lab036-app:1 "$HERE/app" >/dev/null || exit 1
for b in iptables nftables; do
  S=st036-29-$b
  log "=== Engine 29, $b ==="
  stand_up "$S" 29 "$b" | tee -a "$LOG"
  docker save lab036-app:1 | on_i "$S" "docker load -q" >/dev/null
  on "$S" "docker network create --subnet 10.36.1.0/24 front >/dev/null
           docker network create --internal $ISO --subnet 10.36.2.0/24 sib-R >/dev/null
           docker run -d --name demo --network sib-R --user 1000 --cap-drop ALL lab036-app:1 python3 /app/demo.py >/dev/null"
  sleep 2
  demo=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"sib-R\").IPAddress}}' demo")
  log "demo on sib-R at $demo, ports published: [$(on "$S" "docker port demo")]"
  for mode in any front; do
    on "$S" "docker rm -f web >/dev/null 2>&1
      docker run -d --name web --network front -p 127.0.0.1:8787:8787 --user 1000 --cap-drop ALL -e BIND=$mode -e FRONT_SUBNET=10.36.1.0/24 lab036-app:1 python3 /app/web.py >/dev/null"
    sleep 2
    on "$S" "docker network connect sib-R web"   # at run time, as the sandbox service would for run R
    sleep 1
    wf=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"front\").IPAddress}}' web")
    ws=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"sib-R\").IPAddress}}' web")
    log "--- web server BIND=$mode: $(on "$S" "docker logs web 2>&1" | head -1); front=$wf sib-R=$ws"
    log "  web's listening sockets: $(on "$S" "docker exec web netstat -ltn" | awk 'NR>2{print $4}' | tr '\n' ' ')"
    log "  browser (host, 127.0.0.1:8787) via web -> demo:"
    on "$S" "docker run --rm --network host lab036-app:1 python3 /app/client.py $demo:3000 2>&1" | sed 's/^/    /' | tee -a "$LOG"
    A="docker run --rm --network sib-R -v /x:/x:ro py"
    log "  agent@sib-R -> web sib-R addr $ws:8787 : $(on "$S" "$A python3 /x/probe.py $ws 8787")"
    log "  agent@sib-R -> web front addr $wf:8787 (no route): $(on "$S" "$A python3 /x/probe.py $wf 8787")"
    log "  agent@sib-R+NET_ADMIN route 10.36.1.0/24 dev eth0 -> $wf:8787: $(on "$S" "docker run --rm --network sib-R --cap-add NET_ADMIN -v /x:/x:ro py sh -c 'ip route add 10.36.1.0/24 dev eth0 && python3 /x/probe.py $wf 8787'")"
    log "  agent@sib-R -> demo $demo:3000 (its own run's demo, for reference): $(on "$S" "$A python3 /x/probe.py $demo 3000")"
  done
  stand_down "$S"
done
