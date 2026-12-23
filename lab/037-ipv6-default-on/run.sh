#!/bin/sh
# 037 / ASM-37: on a daemon whose default-network-opts turn IPv6 on for new networks, an isolated
# internal network with an explicit EnableIPv6=false (or gateway_mode_ipv6=isolated as well) leaves the
# host's bridge without an IPv6 address, and a host process of another uid reaches its container
# neither over IPv6 nor IPv4. The losing case: the IPv4 mode alone, IPv6 inherited on.
# Engine 28.0.4 (iptables), 29.10.2 (iptables, nftables). Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
DJ='{"default-network-opts":{"bridge":{"com.docker.network.enable_ipv6":"true"}}}'
I4="-o com.docker.network.bridge.gateway_mode_ipv4=isolated"
I6="-o com.docker.network.bridge.gateway_mode_ipv6=isolated"
stand_build
for combo in 28:iptables 29:iptables 29:nftables; do
  v=${combo%%:*}; b=${combo#*:}; S=st037-$v-$b
  log "=== Engine $v, $b, daemon.json $DJ ==="
  stand_up "$S" "$v" "$b" "$DJ" | tee -a "$LOG"
  # the nftables backend does not turn IPv6 forwarding on itself (it refuses an IPv6 network without it)
  [ $b = nftables ] && on "$S" "sysctl -qw net.ipv6.conf.all.forwarding=1 net.ipv6.conf.default.forwarding=1" && log "  (set net.ipv6.conf.all/default.forwarding=1)"
  i=0
  for spec in "internal-v6inherited|--internal" "iso4-v6inherited|--internal $I4" "iso4-v6off|--internal $I4 --ipv6=false" "iso46-v6on|--internal $I4 $I6" "iso46-v6inherited|--internal $I4 $I6"; do
    n=${spec%%|*}; opts=${spec#*|}; i=$((i+1))
    [ $n = iso46-v6on ] && opts="$opts --ipv6"
    if ! out=$(on "$S" "docker network create $opts --subnet 10.37.$i.0/24 $n 2>&1"); then log "[$n] create failed: $out"; continue; fi
    on "$S" "docker run -d --name srv-$n --network $n --user 1000 --cap-drop ALL -v /x:/x:ro py python3 /x/srv.py ::/- >/dev/null"; sleep 1.5
    id=$(on "$S" "docker network inspect -f '{{.Id}}' $n" | cut -c1-12)
    log "[$n] opts: $opts"
    log "  recorded: $(on "$S" "docker network inspect -f 'EnableIPv6={{.EnableIPv6}} Options={{.Options}} IPAM={{.IPAM.Config}}' $n")"
    log "  host bridge: $(on "$S" "ip -br addr show dev br-$id" | tr -s ' ')"
    v4=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$n\").IPAddress}}' srv-$n")
    v6=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$n\").GlobalIPv6Address}}' srv-$n")
    ll=$(on "$S" "docker exec srv-$n ip -6 -o addr show dev eth0 scope link" | awk '{print $4}' | cut -d/ -f1)
    log "  server: v4=$v4 v6=${v6:-none} link-local=${ll:-none}"
    log "  host uid 4242 -> v4             : $(on "$S" "$(as_user python3 /x/cli.py $v4)")"
    [ -n "$v6" ] && log "  host uid 4242 -> v6             : $(on "$S" "$(as_user python3 /x/cli.py $v6)")"
    [ -n "$ll" ] && log "  host uid 4242 -> link-local     : $(on "$S" "$(as_user python3 /x/cli.py $ll%br-$id)")"
    [ -n "$v6" ] && log "  container on $n -> v6 : $(on "$S" "docker run --rm --network $n -v /x:/x:ro py python3 /x/cli.py $v6")"
    log "  container on $n -> v4 : $(on "$S" "docker run --rm --network $n -v /x:/x:ro py python3 /x/cli.py $v4")"
  done
  log "  -- after a restart of the Docker daemon:"
  dockerd_stop "$S"; dockerd_start "$S" "$b"; sleep 2
  for n in iso4-v6off iso46-v6inherited; do
    on "$S" "docker start srv-$n >/dev/null"; sleep 1
    id=$(on "$S" "docker network inspect -f '{{.Id}}' $n" | cut -c1-12)
    v4=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$n\").IPAddress}}' srv-$n")
    v6=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$n\").GlobalIPv6Address}}' srv-$n")
    log "  [$n] EnableIPv6=$(on "$S" "docker network inspect -f '{{.EnableIPv6}}' $n"), host bridge: $(on "$S" "ip -br addr show dev br-$id" | tr -s ' ')"
    log "    host uid 4242 -> v4 $v4: $(on "$S" "$(as_user python3 /x/cli.py $v4)")"
    case "$v6" in ""|"invalid IP") ;; *) log "    host uid 4242 -> v6 $v6: $(on "$S" "$(as_user python3 /x/cli.py $v6)")";; esac
  done
  stand_down "$S"
done
