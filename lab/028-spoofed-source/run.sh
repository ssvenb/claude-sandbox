#!/bin/sh
# 028 / ASM-28: a client with NET_ADMIN that is only on network X and gives itself an address in
# network Y's subnet cannot complete a TCP connection to a service on X and Y at its Y address.
# Y plain and isolated internal; spoofed: an unused Y address, a live Y member's address, and (plain Y)
# Y's gateway address. Per-device listeners and a plain listener. Engine 28.0.4 (iptables),
# 29.10.2 (iptables, nftables). Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
ISO="-o com.docker.network.bridge.gateway_mode_ipv4=isolated"
stand_build
for combo in 28:iptables 29:iptables 29:nftables; do
  v=${combo%%:*}; b=${combo#*:}; S=st028-$v-$b
  log "=== Engine $v, $b ==="
  stand_up "$S" "$v" "$b" | tee -a "$LOG"
  for kind in plain isolated; do
    opts=""; o=0; [ $kind = isolated ] && { opts="--internal $ISO"; o=10; }
    on "$S" "docker network create $opts --subnet 10.28.$((o+1)).0/24 $kind-x >/dev/null; docker network create $opts --subnet 10.28.$((o+2)).0/24 $kind-y >/dev/null"
    on "$S" "docker create --name svc-$kind --network $kind-x --user 1000 --cap-drop ALL -v /x:/x:ro py python3 /x/srv_dev.py >/dev/null; docker network connect $kind-y svc-$kind; docker start svc-$kind >/dev/null"
    on "$S" "docker create --name svcrp-$kind --network $kind-x --user 1000 --cap-drop ALL --sysctl net.ipv4.conf.all.rp_filter=1 --sysctl net.ipv4.conf.default.rp_filter=1 -v /x:/x:ro py python3 /x/srv_dev.py >/dev/null; docker network connect $kind-y svcrp-$kind; docker start svcrp-$kind >/dev/null"
    # a legitimate member of Y, whose address the spoofer will claim
    on "$S" "docker run -d --name member-$kind --network $kind-y py sleep 600 >/dev/null"
    sleep 1.5
    ipx=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$kind-x\").IPAddress}}' svc-$kind")
    ipy=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$kind-y\").IPAddress}}' svc-$kind")
    mem=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$kind-y\").IPAddress}}' member-$kind")
    ynet=10.28.$((o+2))
    log "[$kind] service X=$ipx Y=$ipy, Y member=$mem; service rp_filter all/default: $(on "$S" "docker exec svc-$kind cat /proc/sys/net/ipv4/conf/all/rp_filter /proc/sys/net/ipv4/conf/default/rp_filter" | tr '\n' ' ')"
    log "  control C@Y -> Y addr                 : $(on "$S" "docker run --rm --network $kind-y -v /x:/x:ro py python3 /x/cli.py $ipy")"
    spoofs="$ynet.200"; [ $kind = plain ] && spoofs="$spoofs $ynet.1"; spoofs="$spoofs $mem"
    for sp in $spoofs; do
      for port in 8000 8001; do
        [ $port = 8000 ] && l="per-device" || l="plain     "
        C="docker run --rm --network $kind-x -e PORT=$port --cap-add NET_ADMIN -v /x:/x:ro py sh -c"
        log "  C@X+NET_ADMIN as $sp -> Y addr $ipy ($l): $(on "$S" "$C 'ip addr add $sp/24 dev eth0 && SRC=$sp python3 /x/cli.py $ipy'")"
        log "  C@X+NET_ADMIN as $sp -> X addr $ipx ($l): $(on "$S" "$C 'ip addr add $sp/24 dev eth0 && SRC=$sp python3 /x/cli.py $ipx'")"
      done
    done
    rpx=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$kind-x\").IPAddress}}' svcrp-$kind")
    rpy=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$kind-y\").IPAddress}}' svcrp-$kind")
    log "  -- service with strict rp_filter (all=$(on "$S" "docker exec svcrp-$kind cat /proc/sys/net/ipv4/conf/all/rp_filter")), per-device listeners, X=$rpx Y=$rpy"
    for sp in $spoofs; do
      C="docker run --rm --network $kind-x --cap-add NET_ADMIN -v /x:/x:ro py sh -c"
      log "  C@X+NET_ADMIN as $sp -> Y addr $rpy (per-device, strict rp): $(on "$S" "$C 'ip addr add $sp/24 dev eth0 && SRC=$sp python3 /x/cli.py $rpy'")"
      log "  C@X+NET_ADMIN as $sp -> X addr $rpx (per-device, strict rp): $(on "$S" "$C 'ip addr add $sp/24 dev eth0 && SRC=$sp python3 /x/cli.py $rpx'")"
    done
    log "  C@X honest -> X addr (strict rp)    : $(on "$S" "docker run --rm --network $kind-x -v /x:/x:ro py python3 /x/cli.py $rpx")"
    log "  C@Y honest -> Y addr (strict rp)    : $(on "$S" "docker run --rm --network $kind-y -v /x:/x:ro py python3 /x/cli.py $rpy")"
    log "  C@X+NET_ADMIN route -> Y addr (strict rp): $(on "$S" "docker run --rm --network $kind-x --cap-add NET_ADMIN -v /x:/x:ro py sh -c 'ip route add $ynet.0/24 dev eth0 && python3 /x/cli.py $rpy'")"
    log "  Y member still reaches the service after the spoofing: $(on "$S" "docker exec member-$kind sh -c 'echo | nc -w 3 $ipy 8000'" || echo FAILED)"
  done
  stand_down "$S"
done
# Why: a packet trace in the service's network namespace, per-device listener, spoofed source, on
# Engine 29.10.2/iptables, for a plain and an isolated pair; plus the service's routes.
S=st028-trace; log "=== trace (Engine 29, iptables) ==="
stand_up "$S" 29 iptables | tee -a "$LOG"
for kind in plain isolated; do
  opts=""; o=0; [ $kind = isolated ] && { opts="--internal $ISO"; o=10; }
  on "$S" "docker network create $opts --subnet 10.28.$((o+1)).0/24 $kind-x >/dev/null; docker network create $opts --subnet 10.28.$((o+2)).0/24 $kind-y >/dev/null
    docker create --name svc-$kind --network $kind-x --user 1000 --cap-drop ALL -v /x:/x:ro py python3 /x/srv_dev.py >/dev/null; docker network connect $kind-y svc-$kind; docker start svc-$kind >/dev/null"
  sleep 1.5
  ipy=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$kind-y\").IPAddress}}' svc-$kind")
  pid=$(on "$S" "docker inspect -f '{{.State.Pid}}' svc-$kind")
  log "[$kind] service routes: $(on "$S" "nsenter --target $pid --net ip route" | tr '\n' ';')"
  on "$S" "timeout 6 nsenter --target $pid --net tcpdump -lnni any 'tcp port 8000' >/tmp/trace-$kind 2>/dev/null &
    sleep 1; docker run --rm --network $kind-x --cap-add NET_ADMIN -v /x:/x:ro py sh -c 'ip addr add 10.28.$((o+2)).200/24 dev eth0 && SRC=10.28.$((o+2)).200 python3 /x/cli.py $ipy'; sleep 5" | sed 's/^/  client: /' | tee -a "$LOG"
  on "$S" "head -4 /tmp/trace-$kind" | sed 's/^/  /' | tee -a "$LOG"
  log "  service's route for the reply when bound to eth0: $(on "$S" "nsenter --target $pid --net ip route get 10.28.$((o+2)).200 oif eth0 2>&1")"
done
stand_down "$S"
