#!/bin/sh
# 026 / ASM-26: a container only on network X, with NET_ADMIN and a route it adds to Y's subnet,
# cannot connect to a container only on Y. X/Y: plain/plain, internal/internal, isolated/isolated,
# and the mixed pairs. Engine 28.0.4 (iptables) and 29.10.2 (iptables, nftables). Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
ISO="-o com.docker.network.bridge.gateway_mode_ipv4=isolated"
stand_build
for combo in 28:iptables 29:iptables 29:nftables; do
  v=${combo%%:*}; b=${combo#*:}; S=st026-$v-$b
  log "=== Engine $v, $b ==="
  stand_up "$S" "$v" "$b" | tee -a "$LOG"
  i=0
  for kind in plain internal isolated; do
    for side in a b; do
      i=$((i+1)); opts=""; [ $kind = internal ] && opts="--internal"; [ $kind = isolated ] && opts="--internal $ISO"
      on "$S" "docker network create $opts --subnet 10.26.$i.0/24 $kind-$side >/dev/null"
      on "$S" "docker run -d --name srv-$kind-$side --network $kind-$side --user 1000 --cap-drop ALL -v /x:/x:ro py python3 /x/srv.py 0.0.0.0/- >/dev/null"
    done
  done
  sleep 1
  ip_of() { on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$1\").IPAddress}}' srv-$1"; }
  gw_of() { on "$S" "docker network inspect -f '{{range .IPAM.Config}}{{.Gateway}}{{end}}' $1"; }
  for pair in plain-a:plain-b internal-a:internal-b isolated-a:isolated-b plain-a:isolated-a isolated-a:plain-a internal-a:plain-a plain-a:internal-a; do
    X=${pair%%:*}; Y=${pair#*:}; yip=$(ip_of $Y); ysub=$(on "$S" "docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}}{{end}}' $Y"); xgw=""; case $X in isolated*) ;; *) xgw=$(on "$S" "docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}}{{end}}' $X"); xgw=${xgw%.0/24}.1;; esac
    base="docker run --rm --network $X -v /x:/x:ro"
    log "[X=$X Y=$Y] target $yip"
    log "  same-net control  C@Y -> Y        : $(on "$S" "docker run --rm --network $Y -v /x:/x:ro py python3 /x/cli.py $yip")"
    log "  C@X (no caps added) -> Y          : $(on "$S" "$base py python3 /x/cli.py $yip")"
    log "  C@X+NET_ADMIN route $ysub dev eth0: $(on "$S" "$base --cap-add NET_ADMIN py sh -c 'ip route add $ysub dev eth0 && python3 /x/cli.py $yip'")"
    [ -n "$xgw" ] && \
    log "  C@X+NET_ADMIN route via X gw $xgw: $(on "$S" "$base --cap-add NET_ADMIN py sh -c 'ip route replace $ysub via $xgw dev eth0 && python3 /x/cli.py $yip'")"
    log "  C@X+NET_ADMIN takes an address in Y, on-link: $(on "$S" "$base --cap-add NET_ADMIN py sh -c 'ip addr add ${ysub%.0/24}.200/24 dev eth0 && python3 /x/cli.py $yip'")"
  done
  stand_down "$S"
done
