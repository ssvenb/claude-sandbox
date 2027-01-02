#!/bin/bash
# 081: rules added, changed and taken away while both sessions have a download, a WebSocket and a raw tunnel open.
N=81; . "$(dirname "$0")/../agentgateway/stand.sh"; head1 "081 rules that change"
ca; net a 1; net b 2; net svc 8; service broker svc 8000; gateway a:1 b:2 svc:8; session a 1; session b 2
port() { [ $1 = a ] && echo 3001 || echo 3002; }
open() { # open SESSION SECONDS: three connections that last, each reporting its end
  local s=$1 p; p=$(port $s)
  docker exec "$P-$s" sh -c "curl -s -o /dev/null -w 'download: %{size_download} of $(( $2 * 10 * 1024 )) bytes in %{time_total} s, exit %{exitcode}\n' 'http://gateway:$p/bytes?n=$(( $2 * 10 ))&ms=100' > /tmp/dl" &
  docker exec "$P-$s" sh -c "node /opt/wsc.js ws://gateway:$p/ws $2 > /tmp/ws 2>&1" &
  docker exec "$P-$s" sh -c "curl -s -p -x http://gateway:$p -o /dev/null -w 'tunnel: %{size_download} of $(( $2 * 10 * 1024 )) bytes in %{time_total} s, exit %{exitcode}\n' 'http://broker:8000/bytes?n=$(( $2 * 10 ))&ms=100' > /tmp/tn" & }
ends() { for s in a b; do log "$s | $(in_ $s cat /tmp/dl) | $(in_ $s cat /tmp/tn) | WebSocket: $(in_ $s tail -1 /tmp/ws)"; done; }
code() { in_ b curl -s -m 2 -o /dev/null -w '%{http_code}' http://gateway:3002/; }
until_() { local t0; t0=$(now); for _ in $(seq 100); do local c; c=$(code); if [[ $c =~ ^($1)$ ]]; then log "$2: $c after $(( $(now) - t0 )) ms"; return; fi; sleep .05; done; log "$2: still $c after $(( $(now) - t0 )) ms"; }
RULE='name: b, gateways: sb, policies: {authorization: {rules: [{deny: "true"}]}}'
head2 "b's rule taken away, put back, changed to a refusal, put back; connections open meanwhile"
open a 8; open b 8; sleep 2
config <(grep -v "# b's rule" "$HERE/config.yaml"); until_ 404 "taken away"; config "$HERE/config.yaml"; until_ 200 "put back"
config <(sed "s/name: b, gateways: sb/$RULE/" "$HERE/config.yaml"); until_ 403 "changed to a refusal"; config "$HERE/config.yaml"; until_ 200 "put back"
config <(grep -v "# b's rule" "$HERE/config.yaml"); until_ 404 "taken away, and left so"; wait $(jobs -p | tail -6); ends
head2 "a broken file"; config <(echo "gateways: [nonsense"); sleep 1.5; log "a: $(in_ a curl -s -m 2 -o /dev/null -w '%{http_code}' http://gateway:3001/), the log: $(docker logs "$P-gw" 2>&1 | grep -iE 'error|fail' | tail -1 | cut -c1-200)"
config "$HERE/config.yaml"; until_ 200 "a good one again"
head2 "b's port taken away with its rule (connectionTerminationDeadline 2s)"
open a 8; open b 8; sleep 2; config <(grep -vE "# b's (rule|port)" "$HERE/config.yaml"); until_ 000 "port gone"; wait $(jobs -p | tail -6); ends
head2 "b's rule taken away, then its open connections cut from beside the gateway (ss -K in the gateway's network, NET_ADMIN)"; config "$HERE/config.yaml"; until_ 200 "back"
open a 8; open b 8; sleep 2; config <(grep -v "# b's rule" "$HERE/config.yaml"); until_ 404 "taken away"
t0=$(now); docker run --rm --network "container:$P-gw" --cap-add NET_ADMIN --user 0 $IMG ss -K dst $NET.2.10 >/dev/null; log "cut in $(( $(now) - t0 )) ms, the helper's start included"; wait $(jobs -p | tail -6); ends
head2 "b's network taken from the gateway by Docker for 1 s, then given back"; config "$HERE/config.yaml"; until_ 200 "back"
open a 8; open b 8; sleep 2; docker network disconnect "$P-b" "$P-gw"; until_ 000 "network gone"; docker network connect --alias gateway --ip $NET.2.2 "$P-b" "$P-gw"; until_ 200 "given back"; wait $(jobs -p | tail -6); ends
head2 "a kept-alive connection: 200 on it, the rule goes, the next request on the same connection"
in_ b python3 -c "
import http.client, time
c = http.client.HTTPConnection('gateway', 3002, timeout=5); c.request('GET', '/'); r = c.getresponse(); r.read(); print('first', r.status, flush=True); s = c.sock; time.sleep(2)
c.request('GET', '/'); print('second', c.getresponse().status, 'the same connection:', c.sock is s)" & W=$!; sleep .7; config <(grep -v "# b's rule" "$HERE/config.yaml"); wait $W
log "restarts of the gateway in all this: $(docker inspect -f '{{.RestartCount}}' "$P-gw"), started $(docker inspect -f '{{.State.StartedAt}}' "$P-gw")"
