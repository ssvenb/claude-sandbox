#!/bin/bash
# 085: what a restart of the gateway does to sessions: by docker restart, by SIGKILL, and by a second gateway beside it that takes over.
N=85; . "$(dirname "$0")/../agentgateway/stand.sh"; head1 "085 restart"
ca; net a 1; net svc 8; net out 9 ""; service broker svc 8000; mkdir -p "$WORK/pub"; cp "$HERE/mcp.py" "$WORK/pub/"; chmod 644 "$WORK"/pub/*
docker run -d --name "$P-orch" --network "$P-svc" --network-alias orchestrator -v "$WORK/pub":/ca:ro $IMG python3 -u /ca/mcp.py >/dev/null
gateway a:1 svc:8 out; session a 1; docker exec -d "$P-a" python3 /opt/svc.py session-a 8000; sleep .5
all() { log "$1: path $(in_ a curl -s -m 3 -o /dev/null -w '%{http_code}' http://gateway:3001/sessions/a/x), egress $(in_ a curl -s -m 8 -o /dev/null -w '%{http_code}' -x http://gateway:3000 https://example.com/), TCP $(in_ a curl -s -m 3 -p -x http://gateway:3002 -o /dev/null -w '%{http_code}' http://broker:8000/), MCP $(mcp tools/call), inwards $(docker exec "$P-broker" curl -s -m 3 -o /dev/null -w '%{http_code}' -H 'Host: a.demo.localhost' http://$GWS:8080/)"; }
GWS=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-svc\").IPAddress}}" "$P-gw")
SID=; mcp() { in_ a curl -s -m 3 -o /dev/null -D - -w '%{http_code}' -H "Mcp-Session-Id: $SID" -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' http://gateway:3001/mcp -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"$1\",\"params\":${2:-{\"name\":\"read_session\",\"arguments\":{\"id\":\"1\"\}\}}}" | tr -d '\r' > "$WORK/h"; SID=${SID:-$(sed -n 's/^mcp-session-id: //Ip' "$WORK/h")}; tail -1 "$WORK/h"; }
mcp initialize '{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"x","version":"1"}}' >/dev/null
MSID=$(sed -n 's/^mcp-session-id: //Ip' "$WORK/h"); SID=$MSID
open() { docker exec "$P-a" sh -c "curl -s -o /dev/null -w 'download: %{size_download} of $(( $1 * 10240 )) in %{time_total} s, exit %{exitcode}' 'http://gateway:3001/sessions/a/bytes?n=$(( $1 * 10 ))&ms=100' > /tmp/dl" &
  docker exec "$P-a" sh -c "curl -s -p -x http://gateway:3002 -o /dev/null -w 'tunnel: %{size_download} of $(( $1 * 10240 )) in %{time_total} s, exit %{exitcode}' 'http://broker:8000/bytes?n=$(( $1 * 10 ))&ms=100' > /tmp/tn" &
  docker exec "$P-a" sh -c "node /opt/wsc.js ws://gateway:3001/sessions/a/ws $1 > /tmp/ws 2>&1" &
  docker exec "$P-a" python3 -c "
import time, urllib.request as u
t0 = time.time(); bad = []
while time.time() - t0 < $1:
    try: u.urlopen('http://gateway:3001/sessions/a/poll', timeout=1).read()
    except Exception: bad.append(time.time() - t0)
    time.sleep(.05)
print('new requests, 20 a second: ' + (f'{len(bad)} failed, between {bad[0]:.2f} and {bad[-1]:.2f} s: {bad[-1]-bad[0]:.2f} s away' if bad else 'none failed'))" > "$WORK/poll" & }
ends() { wait $(jobs -p | tail -4); log "$(in_ a cat /tmp/dl) | $(in_ a cat /tmp/tn) | WebSocket: $(in_ a tail -1 /tmp/ws)"; cat "$WORK/poll"; }
all "before"
head2 "docker restart (stop signal, then SIGKILL after 3 s), 2 s after the connections were opened"; open 6; sleep 2; T=$(now); docker restart -t 3 "$P-gw" >/dev/null; log "docker restart took $(( $(now) - T )) ms"; ends; all "after, the MCP session of before"
head2 "SIGKILL, then docker start"; open 6; sleep 2; docker kill "$P-gw" >/dev/null; T=$(now); docker start "$P-gw" >/dev/null; log "docker start took $(( $(now) - T )) ms"; ends; all "after"
handover() { # handover OLD NEW: NEW starts beside OLD under the same name with the config as it is now, then OLD is told to stop
  docker create --name "$P-$2" --sysctl net.ipv4.ip_forward=0 -v "$WORK/c":/c:ro $GWIMG -f /c/config.yaml >/dev/null; docker network disconnect bridge "$P-$2"; for n in a svc out; do docker network connect --alias gateway "$P-$n" "$P-$2"; done
  docker start "$P-$2" >/dev/null; for _ in $(seq 50); do docker logs "$P-$2" 2>&1 | grep -q "started bind" && break; sleep .05; done; docker kill -s TERM "$P-$1" >/dev/null; T=$(now); }
gone() { for _ in $(seq 60); do [ "$(docker inspect -f '{{.State.Running}}' "$P-$1")" = false ] && break; sleep .5; done; log "the old gateway ended $(( ($(now) - T) / 1000 )) s after its signal"; GWS=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-svc\").IPAddress}}" "$P-$2"); all "after, by the new one alone"; }
head2 "a second gateway takes over, as config.yaml is: started beside the first under the same name, then the first is told to stop"
open 8; sleep 2; handover gw gw2; ends; gone gw gw2
head2 "the same whole, with connectionMinTerminationDeadline 15s in the gateway that goes"
sed "s/@NET@/$NET/g; s/connectionTerminationDeadline: 30s/&, connectionMinTerminationDeadline: 15s/" "$HERE/config.yaml" > "$WORK/min.yaml"; config "$WORK/min.yaml"; handover gw2 gw3; gone gw2 gw3
open 8; sleep 2; handover gw3 gw4; ends; gone gw3 gw4
config "$HERE/config.yaml"; head2 "one kind of connection alone (8 s long) when the gateway is told to stop after 2 s: does it wait? Without and with connectionMinTerminationDeadline"
alone() { # alone NAME MINIMUM COMMAND: a gateway of its own on a's network
  local g="$P-alone-$1-$2"; mkdir -p "$WORK/$1$2"; cp "$WORK"/c/* "$WORK/$1$2/"; [ "$2" = none ] || sed -i "s/connectionTerminationDeadline: 30s/&, connectionMinTerminationDeadline: $2/" "$WORK/$1$2/config.yaml"; chmod -R a+rX "$WORK/$1$2"
  docker create --name "$g" --sysctl net.ipv4.ip_forward=0 -v "$WORK/$1$2":/c:ro $GWIMG -f /c/config.yaml >/dev/null; docker network disconnect bridge "$g"; for n in a svc out; do docker network connect $([ $n = a ] && echo "--alias g-$1-$2") "$P-$n" "$g"; done; docker start "$g" >/dev/null
  for _ in $(seq 50); do docker logs "$g" 2>&1 | grep -q "started bind" && break; sleep .05; done
  docker exec "$P-a" sh -c "${3//GW/g-$1-$2}" > "$WORK/out-$1-$2" 2>&1 & local w=$!; sleep 2; local t; t=$(now); docker kill -s TERM "$g" >/dev/null; docker wait "$g" >/dev/null; t=$(( $(now) - t )); wait $w; log "$1, minimum $2: $(tail -1 "$WORK/out-$1-$2") | the gateway ended $t ms after its signal"; }
DL="curl -s -o /dev/null -w '%{size_download} of 81920 bytes, exit %{exitcode}'"
for m in none 12s; do
  alone download $m "$DL 'http://GW:3001/sessions/a/bytes?n=80&ms=100'" & alone tunnel $m "$DL -p -x http://GW:3002 'http://broker:8000/bytes?n=80&ms=100'" & alone websocket $m "node /opt/wsc.js ws://GW:3001/sessions/a/ws 8" & done; wait $(jobs -p | tail -6)
