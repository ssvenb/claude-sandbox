#!/bin/sh
# 029 / ASM-29: two containers on a bridge network created with enable_icc=false cannot connect to
# each other, and each reaches the internet, on a host with br_netfilter loaded.
# This sandbox has no br_netfilter (and cannot load modules), so this run records:
#  (1) whether Docker accepts the option without it;
#  (2) with DOCKER_IGNORE_BR_NETFILTER_ERROR=1, whether ICC is really off (the losing case);
#  (3) an alternative without br_netfilter, on a plain (ICC on) network as Docker makes it without the
#      option: a root-owned nftables bridge table dropping frames forwarded between ports of the egress
#      bridge, probed also by a NET_ADMIN member that routes to its peer via the gateway (hairpin);
#  (4) the same plus a root-owned inet forward rule dropping traffic routed from the egress bridge back
#      into it.
# Engine 28.0.4, 29.10.2 (iptables, nftables). On a real host, run host-run.sh. Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
NET="egress"; BASEOPT="-o com.docker.network.bridge.name=br-egress --subnet 10.29.0.0/24"
ICCOFF="-o com.docker.network.bridge.enable_icc=false"
# Containers of this sandbox's Docker have no internet (see the first log line), so "the internet" is a
# server outside the stand-in host: a container on the sandbox's own Docker, reached through the
# stand-in's forwarding and masquerading.
INET_PORT=8000
ip_of() { on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$NET\").IPAddress}}' $1"; }
members() {  # start ca, cb (servers) and cn (a member with NET_ADMIN)
  for c in ca cb; do on "$S" "docker run -d --name $c --network $NET -v /x:/x:ro py python3 /x/srv.py 0.0.0.0/- >/dev/null"; done
  on "$S" "docker run -d --name cn --network $NET --cap-add NET_ADMIN -v /x:/x:ro py sleep 3600 >/dev/null"; sleep 1.5
}
probe() {  # tag
  a=$(ip_of ca); b=$(ip_of cb)
  log "  [$1] b -> a ($a): $(on "$S" "docker exec cb python3 /x/cli.py $a")"
  log "  [$1] a -> b ($b): $(on "$S" "docker exec ca python3 /x/cli.py $b")"
  log "  [$1] NET_ADMIN member, route $a/32 via gateway 10.29.0.1 -> a: $(on "$S" "docker exec cn sh -c 'ip route replace $a/32 via 10.29.0.1 && python3 /x/cli.py $a; ip route del $a/32'")"
  log "  [$1] a -> internet $INET:$INET_PORT: $(on "$S" "docker exec -e PORT=$INET_PORT ca python3 /x/cli.py $INET")"
  log "  [$1] b -> internet $INET:$INET_PORT: $(on "$S" "docker exec -e PORT=$INET_PORT cb python3 /x/cli.py $INET")"
}
reset() { on "$S" "docker rm -f ca cb cn >/dev/null 2>&1; docker network rm $NET >/dev/null 2>&1; nft delete table bridge cs_egress_icc 2>/dev/null; nft delete table inet cs_egress_fwd 2>/dev/null; true"; }
stand_build
docker rm -f st029-inet >/dev/null 2>&1
docker run -d --name st029-inet -v "$HERE":/x:ro lab-py:pinned python3 /x/srv.py 0.0.0.0/- >/dev/null
INET=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' st029-inet)
log "real internet from a container of the sandbox's Docker: $(docker run --rm -e PORT=443 -v "$HERE":/x:ro lab-py:pinned python3 /x/cli.py 1.1.1.1)"
log "internet stand-in: $INET:$INET_PORT (outside every stand-in host)"
for combo in 28:iptables 29:iptables 29:nftables; do
  v=${combo%%:*}; b=${combo#*:}; S=st029-$v-$b
  log "=== Engine $v, $b ==="
  stand_up "$S" "$v" "$b" | tee -a "$LOG"
  log "  /proc/sys/net/bridge: $(on "$S" "ls /proc/sys/net/bridge 2>&1")"
  log "  modprobe br_netfilter: $(on "$S" "modprobe br_netfilter 2>&1 | tr '\n' ' ' || true")"
  log "(1) create with enable_icc=false: $(on "$S" "docker network create $ICCOFF $BASEOPT $NET 2>&1" | cut -c1-300)"
  # (2) the daemon told to ignore the missing module
  dockerd_stop "$S"
  bk=""; [ $b = nftables ] && bk="--firewall-backend=nftables"
  docker exec -d -e DOCKER_IGNORE_BR_NETFILTER_ERROR=1 "$S" sh -c "exec dockerd $bk >>/var/log/dockerd.log 2>&1"
  on "$S" 'for i in $(seq 60); do docker info >/dev/null 2>&1 && exit 0; sleep 0.5; done; exit 1'
  on "$S" "docker network create $ICCOFF $BASEOPT $NET >/dev/null" && log "(2) created with DOCKER_IGNORE_BR_NETFILTER_ERROR=1: $(on "$S" "docker network inspect -f '{{.Options}}' $NET")"
  members; probe "(2) icc=false, override, no br_netfilter"
  reset; dockerd_stop "$S"; dockerd_start "$S" "$b"
  # (3) a plain network (ICC on, as Docker makes it without br_netfilter) + root's bridge table
  on "$S" "docker network create $BASEOPT $NET >/dev/null"; members
  log "(3) plain network (ICC on), no root table:"; probe "(3a) ICC on, no table"
  on "$S" "nft -f /x/egress-bridge.nft"
  log "    root's bridge table: $(on "$S" "nft list table bridge cs_egress_icc" | tr -s ' \n\t' ' ')"
  probe "(3b) ICC on + bridge table"
  # (4) + root's inet forward rule against the routed hairpin
  on "$S" "nft -f /x/egress-forward.nft"
  log "(4) root's forward table: $(on "$S" "nft list table inet cs_egress_fwd" | tr -s ' \n\t' ' ')"
  probe "(4) ICC on + bridge table + forward table"
  log "    counters: $(on "$S" "nft list table bridge cs_egress_icc; nft list table inet cs_egress_fwd" | grep counter | tr -s ' \t' ' ' | tr '\n' ';')"
  stand_down "$S"
done
docker rm -f st029-inet >/dev/null
