#!/bin/sh
# 029 / ASM-29: two containers on a bridge network created with enable_icc=false cannot connect to
# each other, and each reaches the internet, on a host with br_netfilter loaded.
# This sandbox has no br_netfilter (and cannot load modules), so this run records: (1) whether Docker
# accepts the option without it, (2) with DOCKER_IGNORE_BR_NETFILTER_ERROR=1, whether ICC is really off
# (the losing case), (3) an alternative without br_netfilter: a root-owned nftables *bridge* table
# that drops frames forwarded between ports of the egress bridge. Engine 28.0.4, 29.10.2 (iptables,
# nftables). On a real host, run host-run.sh instead. Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
NET="egress"; OPT="-o com.docker.network.bridge.enable_icc=false -o com.docker.network.bridge.name=br-egress --subnet 10.29.0.0/24"
# Containers of this sandbox's Docker have no internet (only the sandbox's own processes do: see
# results/run.log's first lines), so "the internet" is a server outside the stand-in host: a container
# on the sandbox's own Docker, reached through the stand-in's forwarding and masquerading.
INET_PORT=8000
probe() {  # tag
  a=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$NET\").IPAddress}}' ca")
  b=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$NET\").IPAddress}}' cb")
  log "  [$1] b -> a ($a): $(on "$S" "docker exec cb python3 /x/cli.py $a")"
  log "  [$1] a -> b ($b): $(on "$S" "docker exec ca python3 /x/cli.py $b")"
  log "  [$1] a -> internet $INET:$INET_PORT: $(on "$S" "docker exec -e PORT=$INET_PORT ca python3 /x/cli.py $INET")"
  log "  [$1] b -> internet $INET:$INET_PORT: $(on "$S" "docker exec -e PORT=$INET_PORT cb python3 /x/cli.py $INET")"
}
stand_build
docker rm -f st029-inet >/dev/null 2>&1
docker run -d --name st029-inet -v "$HERE":/x:ro lab-py:pinned python3 /x/srv.py 0.0.0.0/- >/dev/null
INET=$(docker inspect -f '{{.NetworkSettings.IPAddress}}' st029-inet)
[ -z "$INET" ] && INET=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' st029-inet)
log "real internet from a container of the sandbox's Docker: $(docker run --rm -e PORT=443 -v "$HERE":/x:ro lab-py:pinned python3 /x/cli.py 1.1.1.1)"
log "internet stand-in: $INET:$INET_PORT (outside every stand-in host)"
for combo in 28:iptables 29:iptables 29:nftables; do
  v=${combo%%:*}; b=${combo#*:}; S=st029-$v-$b
  log "=== Engine $v, $b ==="
  stand_up "$S" "$v" "$b" | tee -a "$LOG"
  log "  /proc/sys/net/bridge: $(on "$S" "ls /proc/sys/net/bridge 2>&1")"
  log "  modprobe br_netfilter: $(on "$S" "modprobe br_netfilter 2>&1 || echo failed")"
  log "  create with enable_icc=false: $(on "$S" "docker network create $OPT $NET 2>&1" | cut -c1-300)"
  # (2) the daemon told to ignore the missing module
  dockerd_stop "$S"
  bk=""; [ $b = nftables ] && bk="--firewall-backend=nftables"
  docker exec -d -e DOCKER_IGNORE_BR_NETFILTER_ERROR=1 "$S" sh -c "exec dockerd $bk >>/var/log/dockerd.log 2>&1"
  on "$S" 'for i in $(seq 60); do docker info >/dev/null 2>&1 && exit 0; sleep 0.5; done; exit 1'
  on "$S" "docker network rm $NET >/dev/null 2>&1; docker network create $OPT $NET >/dev/null" && log "  created with DOCKER_IGNORE_BR_NETFILTER_ERROR=1: $(on "$S" "docker network inspect -f '{{.Options}}' $NET")"
  for c in ca cb; do on "$S" "docker run -d --name $c --network $NET -v /x:/x:ro py python3 /x/srv.py 0.0.0.0/- >/dev/null"; done; sleep 1.5
  probe "icc=false, no br_netfilter"
  # (3) root's nftables bridge table: drop frames bridged from one port of br-egress to another
  on "$S" "nft -f - <<'NFT'
table bridge cs_egress_icc {
  chain forward {
    type filter hook forward priority 0; policy accept;
    meta ibrname \"br-egress\" counter drop
  }
}
NFT"
  log "  root's table: $(on "$S" "nft list table bridge cs_egress_icc" | tr -s ' \n' ' ')"
  probe "icc=false + nft bridge table"
  log "  counter after: $(on "$S" "nft list table bridge cs_egress_icc" | grep counter | tr -s ' ')"
  stand_down "$S"
done
docker rm -f st029-inet >/dev/null
