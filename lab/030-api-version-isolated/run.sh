#!/bin/sh
# 030 / ASM-30: a network created through the Engine API at the broker's /v1.41 with Internal and
# gateway_mode_ipv4=isolated gets no address on the host's bridge (as at /v1.48), or the daemon
# refuses it at /v1.41 and accepts it at /v1.48. Engine 27.5.1 (before the mode existed: the losing case), 28.0.4 and 29.10.2. Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
stand_build
for combo in 27:iptables 28:iptables 29:iptables 29:nftables; do
  v=${combo%%:*}; b=${combo#*:}; S=st030-$v-$b
  log "=== Engine $v, $b ==="
  stand_up "$S" "$v" "$b" | tee -a "$LOG"
  log "  daemon API: $(on "$S" "docker version --format '{{.Server.APIVersion}} (min {{.Server.MinAPIVersion}})'")"
  i=0
  for ver in v1.41 v1.44 v1.48; do
    i=$((i+1)); n=iso-${ver#v}
    log "$(on "$S" "python3 /x/api.py $ver $n 10.30.$i.0/24")"
    id=$(on "$S" "docker network inspect -f '{{.Id}}' $n 2>/dev/null" | cut -c1-12)
    [ -z "$id" ] && continue
    log "  host bridge br-$id: $(on "$S" "ip -br addr show dev br-$id" | tr -s ' ')"
    on "$S" "docker run -d --name srv-$n --network $n --user 1000 --cap-drop ALL -v /x:/x:ro py python3 /x/srv.py >/dev/null"; sleep 1
    sip=$(on "$S" "docker inspect -f '{{(index .NetworkSettings.Networks \"$n\").IPAddress}}' srv-$n")
    log "  host uid 4242 -> $sip: $(on "$S" "$(as_user python3 /x/cli.py $sip)")"
    log "  container on $n -> $sip: $(on "$S" "docker run --rm --network $n -v /x:/x:ro py python3 /x/cli.py $sip")"
  done
  # the losing alternative: the same body without the option (what a broker that drops it would make)
  log "  without the option, at /v1.41:"
  log "  $(on "$S" "python3 /x/api.py v1.41 plain-int 10.30.9.0/24 false none")"
  id=$(on "$S" "docker network inspect -f '{{.Id}}' plain-int" | cut -c1-12)
  log "  host bridge br-$id: $(on "$S" "ip -br addr show dev br-$id" | tr -s ' ')"
  stand_down "$S"
done
