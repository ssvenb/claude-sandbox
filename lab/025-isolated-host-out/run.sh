#!/bin/sh
# 025 / ASM-25: does an isolated internal network keep host processes of another uid out,
# where a plain --internal (and a plain) network does not? On Engine 28.0.4 (iptables) and
# 29.10.2 (iptables and nftables). Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
stand_build
for combo in 28:iptables 29:iptables 29:nftables; do
  v=${combo%%:*}; b=${combo#*:}; S=st025-$v-$b
  log "=== Engine $v, $b ==="
  stand_up "$S" "$v" "$b" | tee -a "$LOG"
  on "$S" "docker network create plain >/dev/null; docker network create --internal internal >/dev/null
           docker network create --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated isolated >/dev/null"
  for n in plain internal isolated; do
    on "$S" "docker run -d --name srv-$n --network $n --user 1000 --cap-drop ALL -v /x:/x:ro py python3 /x/srv.py ::/- >/dev/null"
    id=$(on "$S" "docker network inspect -f '{{.Id}}' $n" | cut -c1-12)
    ip=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$n\").IPAddress}}' srv-$n")
    gw=$(on "$S" "docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}} gw={{.Gateway}}{{end}}' $n")
    br=$(on "$S" "ip -br addr show dev br-$id" | tr -s ' ')
    sleep 1
    log "[$n] subnet=$gw server=$ip host bridge: $br"
    log "  host uid 4242 -> $n: $(on "$S" "$(as_user python3 /x/cli.py $ip)")"
    log "  host root     -> $n: $(on "$S" "python3 /x/cli.py $ip")"
    log "  container@$n  -> $n: $(on "$S" "docker run --rm --network $n -v /x:/x:ro py python3 /x/cli.py $ip")"
    if [ $n = isolated ]; then
      log "  host routes to it: $(on "$S" "ip route show | grep br-$id || echo none")"
      on "$S" "ip route add ${gw%% *} dev br-$id"   # only root can do this; it shows what the isolation rests on
      log "  host root adds 'ip route add ${gw%% *} dev br-$id', then uid 4242 -> isolated: $(on "$S" "$(as_user python3 /x/cli.py $ip)")"
    fi
    ll=$(on "$S" "docker exec srv-$n ip -6 -o addr show dev eth0 scope link" | awk '{print $4}' | cut -d/ -f1)
    log "  server's IPv6 link-local: ${ll:-none} (disable_ipv6=$(on "$S" "docker exec srv-$n cat /proc/sys/net/ipv6/conf/eth0/disable_ipv6"))"
    [ -n "$ll" ] && log "  host uid 4242 -> $n link-local: $(on "$S" "$(as_user python3 /x/cli.py $ll%br-$id)")"
  done
  stand_down "$S"
done
log "=== verdict lines ==="
grep -E "host uid 4242 -> |container@isolated|link-local:" "$LOG" | sed 's/^/  /'
