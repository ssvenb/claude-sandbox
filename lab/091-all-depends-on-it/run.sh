#!/bin/bash
# 091: everything internal goes through the gateway: stopped, killed, handed over to a second one, and with two standing side by side. On 62 networks.
N=91; . "$(dirname "$0")/../agentgateway/stand.sh"; . "$STAND/own.sh"; export PYTHONDONTWRITEBYTECODE=1
conf() { python3 - "$1" > "$WORK/c/.n" <<X
import json, sys; sys.path.insert(0, "$HERE"); from generate import config
c = [{"address": "$NET.2.10", "kind": "driver", "run": ""}, {"address": "$NET.3.10", "kind": "executor", "run": "a"}, {"address": "$NET.4.10", "kind": "agent", "run": "a"}]
c += [{"address": f"10.191.{i}.10", "kind": "demo", "run": f"r{i}"} for i in range(58)]
print(json.dumps(config({"services": {"sandbox": "$NET.1.10:8000"}, "containers": c, "minimum": sys.argv[1], "deadline": "12s"}), indent=1))
X
  chmod 644 "$WORK/c/.n"; mv "$WORK/c/.n" "$WORK/c/config.yaml"; }
conf 8s; cp "$WORK/c/config.yaml" "$HERE/config.yaml"; head1 "091 all depends on it"; rm "$HERE/config.yaml"
ownall <<X
service 1 -- python3 -u /x/service.py
driver 2 -- sleep infinity
exec-a 3 -- sleep infinity
agent-a 4 -- sleep infinity
X
seq 0 57 | xargs -P 8 -I{} docker network create --subnet 10.191.{}.0/24 $ISO "$P-more-{}" >/dev/null
make() { # make NAME: a gateway on all 62 networks, not started
  docker create --name "$P-$1" --restart unless-stopped --sysctl net.ipv4.ip_forward=0 -v "$WORK/c":/c:ro $GWIMG -f /c/config.yaml >/dev/null; docker network disconnect bridge "$P-$1"
  for n in service driver exec-a agent-a $(seq -f 'more-%g' 0 57); do docker network connect --alias gateway --alias sandbox "$P-$n" "$P-$1"; done; }
up() { docker logs --since "$2" "$P-$1" 2>&1 | grep -q "started bind"; }
T=$(now); make gw; log "a gateway made and put on 62 networks, before its start: $(( $(now) - T )) ms"; T=$(now); docker start "$P-gw" >/dev/null; until in_ driver curl -sf -m 1 -o /dev/null http://sandbox/list; do sleep .05; done; log "docker start, until its first answer: $(( $(now) - T )) ms"
ACTORS="driver:/list:events:/events exec-a:/runs/a/token:events:/runs/a/jobs agent-a::tunnel:/runs/a/tunnel"
begin() { for c in driver exec-a agent-a; do in_ $c rm -f /tmp/stop; done; for x in $ACTORS; do IFS=: read c poll kind path <<< "$x"
  docker exec "$P-$c" python3 /x/hold.py $kind $path > "$WORK/h-$c" 2>&1 & [ -z "$poll" ] || docker exec "$P-$c" python3 /x/poll.py $poll > "$WORK/p-$c" 2>&1 & done; sleep 2; }
finish_() { for c in driver exec-a agent-a; do in_ $c touch /tmp/stop; done; sleep 1.5; for c in driver exec-a agent-a; do log "  $c: $(cat "$WORK/h-$c")$([ ! -s "$WORK/p-$c" ] || echo " | $(cat "$WORK/p-$c")")"; rm -f "$WORK/p-$c"; done; }
kill_() { docker run --rm --pid host --privileged --user 0 $IMG kill -9 "$(docker inspect -f '{{.State.Pid}}' "$P-$1")"; }
head2 "stopped: does anything reach anything?"
docker stop -t 0 "$P-gw" >/dev/null
for c in driver exec-a agent-a; do log "  $c: by name $(in_ $c curl -s -m 2 -o /dev/null -w '%{http_code}' http://sandbox/list), by the gateway's address $(in_ $c curl -s -m 2 -o /dev/null -w '%{http_code}' "http://$NET.$(case $c in driver) echo 2;; exec-a) echo 3;; *) echo 4;; esac).2/list"), the service's address $(in_ $c curl -s -m 2 -o /dev/null -w '%{http_code}' http://$NET.1.10:8000/list)"; done
docker start "$P-gw" >/dev/null; sleep .5
head2 "killed (SIGKILL to its process, as in a crash), and started again by Docker"; begin; kill_ gw; sleep 1; until in_ driver curl -sf -m 1 -o /dev/null http://sandbox/list; do sleep .1; done; sleep 1; finish_
head2 "handed over: a second one is made and started beside it, then the first is told to stop (connectionTerminationDeadline 12 s, the minimum 8 s)"
begin; T=$(now); make gw2; log "  the second made and on all networks after $(( $(now) - T )) ms"; docker start "$P-gw2" >/dev/null; until docker logs "$P-gw2" 2>&1 | grep -q "started bind"; do sleep .05; done; log "  it listens after $(( $(now) - T )) ms"; docker update --restart no "$P-gw" >/dev/null; docker kill -s TERM "$P-gw" >/dev/null; T=$(now)
docker wait "$P-gw" >/dev/null; log "  the first ended $(( $(now) - T )) ms after it was told to"; sleep .5; finish_
head2 "two standing side by side (the first started again), and one of them killed"
conf 0s; docker start "$P-gw" >/dev/null; until up gw 3s; do sleep .05; done; begin; docker update --restart no "$P-gw2" >/dev/null; kill_ gw2; sleep 3; finish_; log "  memory of one: $(docker stats --no-stream --format '{{.MemUsage}}' "$P-gw")"
