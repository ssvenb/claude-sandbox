#!/bin/sh
# 038 / ASM-38: a root-owned nftables table with an output-hook rule rejecting new connections from
# the host's processes to an egress network's subnet keeps a process of any uid on the host from
# connecting to a container's port there; the container still reaches the internet (a stand-in outside
# the host) and gets answers; the rule stays after the Docker daemon restarts.
# Engine 28.0.4 (iptables), 29.10.2 (iptables, nftables). Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
stand_build
# "the internet": containers of this sandbox's Docker have none (see 029), so a server outside the
# stand-in host, reached through its forwarding and masquerading
docker rm -f st038-inet >/dev/null 2>&1
docker run -d --name st038-inet -v "$HERE":/x:ro lab-py:pinned python3 /x/srv.py 0.0.0.0/- >/dev/null
INET=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' st038-inet)
log "internet stand-in: $INET:8000"
probe() {  # tag
  log "  [$1] host uid 4242 -> container $A:8000      : $(on "$S" "$(as_user python3 /x/cli.py $A)")"
  log "  [$1] host uid 1000 -> container $A:8000      : $(on "$S" "setpriv --reuid 1000 --regid 1000 --clear-groups python3 /x/cli.py $A")"
  log "  [$1] host root     -> container $A:8000      : $(on "$S" "python3 /x/cli.py $A")"
  log "  [$1] host uid 4242 -> published 127.0.0.1:18000: $(on "$S" "PORT=18000 $(as_user python3 /x/cli.py 127.0.0.1)")"
  log "  [$1] host uid 4242 -> container UDP $A:7000  : $(on "$S" "$(as_user python3 /x/udp.py cli $A 7000)")"
  log "  [$1] container -> internet $INET:8000   : $(on "$S" "docker exec eg python3 /x/cli.py $INET")"
  log "  [$1] container -> host listener 10.38.0.1:9000: $(on "$S" "docker exec -e PORT=9000 eg python3 /x/cli.py 10.38.0.1")"
  log "  [$1] other container on egress -> container: $(on "$S" "docker run --rm --network egress -v /x:/x:ro py python3 /x/cli.py $A")"
}
for combo in 28:iptables 29:iptables 29:nftables; do
  v=${combo%%:*}; b=${combo#*:}; S=st038-$v-$b
  log "=== Engine $v, $b ==="
  stand_up "$S" "$v" "$b" | tee -a "$LOG"
  on "$S" "docker network create --subnet 10.38.0.0/24 -o com.docker.network.bridge.name=br-egress egress >/dev/null"
  on "$S" "docker run -d --name eg --network egress -p 127.0.0.1:18000:8000 -v /x:/x:ro py python3 /x/srv.py 0.0.0.0/- >/dev/null"
  on "$S" "docker exec -d eg python3 /x/udp.py srv 7000"
  # a host service the container may call (answers must still come back through the rule)
  docker exec -d "$S" sh -c "PORT=9000 exec python3 /x/srv.py 10.38.0.1/-"
  sleep 1.5
  A=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"egress\").IPAddress}}' eg")
  probe "no rule"
  on "$S" "nft -f /x/egress-host-tcponly.nft"
  probe "TCP-only rule (losing alternative)"
  on "$S" "nft delete table inet cs_egress_host; nft -f /x/egress-host.nft"
  log "  root's table loaded: $(on "$S" "nft list table inet cs_egress_host" | tr -s ' \n\t' ' ')"
  probe "rule"
  log "  -- restart of the Docker daemon"
  dockerd_stop "$S"; dockerd_start "$S" "$b"; on "$S" "docker start eg >/dev/null; docker exec -d eg python3 /x/udp.py srv 7000"; sleep 1.5
  A=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"egress\").IPAddress}}' eg")
  log "  table after restart: $(on "$S" "nft list table inet cs_egress_host 2>&1" | tr -s ' \n\t' ' ')"
  log "  docker's tables after restart: $(on "$S" "nft list tables" | tr '\n' ';')"
  probe "rule, after dockerd restart"
  stand_down "$S"
done
docker rm -f st038-inet >/dev/null
