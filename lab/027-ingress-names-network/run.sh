#!/bin/sh
# 027 / ASM-27: a multi-homed service (uid 1000, --cap-drop ALL), one SO_BINDTODEVICE listener per
# interface, gets each connection of a client that is only on X on X's listener, peer in X's subnet,
# also when the client has NET_ADMIN and connects to the service's Y (or Z) address; the local
# address then names Y. For plain and isolated internal networks, on Engine 28.0.4 (iptables) and
# 29.10.2 (iptables, nftables). Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
ISO="-o com.docker.network.bridge.gateway_mode_ipv4=isolated"
stand_build
for combo in 28:iptables 29:iptables 29:nftables; do
  v=${combo%%:*}; b=${combo#*:}; S=st027-$v-$b
  log "=== Engine $v, $b ==="
  stand_up "$S" "$v" "$b" | tee -a "$LOG"
  for kind in plain isolated; do
    opts=""; [ $kind = isolated ] && opts="--internal $ISO"
    n=0; for net in x y z; do n=$((n+1)); [ $kind = isolated ] && n=$((n+3)); on "$S" "docker network create $opts --subnet 10.27.$n.0/24 $kind-$net >/dev/null"; done
    on "$S" "docker run -d --name svc-$kind --network $kind-x --user 1000 --cap-drop ALL -v /x:/x:ro py python3 /x/srv_dev.py >/dev/null; docker network connect $kind-y svc-$kind; docker network connect $kind-z svc-$kind"
    on "$S" "docker restart -t 1 svc-$kind >/dev/null"   # listeners start once all three interfaces exist
    sleep 1.5
    log "[$kind] service: $(on "$S" "docker logs svc-$kind" | tail -1); uid/caps: $(on "$S" "docker exec svc-$kind sh -c 'id -u; grep CapEff /proc/1/status'" | tr '\n' ' ')"
    log "  interfaces: $(on "$S" "docker exec svc-$kind ip -o -4 addr show" | awk '$2!="lo"{printf "%s=%s ", $2, $4}')"
    ipx=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$kind-x\").IPAddress}}' svc-$kind")
    ipy=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$kind-y\").IPAddress}}' svc-$kind")
    ipz=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$kind-z\").IPAddress}}' svc-$kind")
    suby=${ipy%.*}.0/24; subz=${ipz%.*}.0/24
    C="docker run --rm --network $kind-x -v /x:/x:ro"
    for port in 8000 8001; do
      [ $port = 8000 ] && what="per-device listeners" || what="plain 0.0.0.0 listener (losing alternative)"
      log "  -- $what, client only on $kind-x ($ipx is the service's X address)"
      log "  C@X -> X addr                       : $(on "$S" "$C -e PORT=$port py python3 /x/cli.py $ipx")"
      log "  C@X+NET_ADMIN route -> Y addr $ipy : $(on "$S" "$C -e PORT=$port --cap-add NET_ADMIN py sh -c 'ip route add $suby dev eth0 && python3 /x/cli.py $ipy'")"
      log "  C@X+NET_ADMIN route -> Z addr $ipz : $(on "$S" "$C -e PORT=$port --cap-add NET_ADMIN py sh -c 'ip route add $subz dev eth0 && python3 /x/cli.py $ipz'")"
    done
    log "  C@Y -> Y addr (control)             : $(on "$S" "docker run --rm --network $kind-y -v /x:/x:ro py python3 /x/cli.py $ipy")"
  done
  stand_down "$S"
done
