#!/bin/sh
# 031 / ASM-31: 300 isolated internal /28 networks from one /16, one container on 150 of them, a TCP
# connection to it on each, every create/connect/disconnect/remove timed. In a stand-in host (dind),
# Engine 29.10.2 (iptables, then nftables) and 28.0.4 (iptables). Writes results/.
set -u
. "$(dirname "$0")/stand.sh"
mkdir -p "$HERE/results"
stand_build
for combo in 29:iptables 29:nftables 28:iptables; do
  v=${combo%%:*}; b=${combo#*:}; S=st031-$v-$b; LOG="$HERE/results/run-$v-$b.log"
  stand_up "$S" "$v" "$b" | tee "$LOG"
  on "$S" "docker info --format 'default-address-pools: {{json .DefaultAddressPools}}'" | tee -a "$LOG"
  docker exec "$S" sh -c "mkdir -p /results && python3 /x/scale.py 300 150" 2>&1 | tee -a "$LOG"
  docker cp "$S:/results/series.json" "$HERE/results/series-$v-$b.json" >/dev/null
  stand_down "$S"
done
