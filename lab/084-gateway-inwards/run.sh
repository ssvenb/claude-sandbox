#!/bin/bash
# 084: from the user's browser to a session's HTTP server and WebSocket, at a name for each session.
N=84; . "$(dirname "$0")/../agentgateway/stand.sh"; head1 "084 inwards"
ca; net a 1; net b 2; net front 9 ""
GWARGS="-p 127.0.0.1:18084:8080" gateway front a:1 b:2; session a 1; session b 2
for s in a b; do docker exec -d "$P-$s" sh -c "python3 -u /opt/svc.py session-$s 8000 > /tmp/log 2>&1"; done; sleep 1
c() { curl -s -m 4 -w ' %{http_code}' "$@" | tr -d '\n' | cut -c1-130; }
head2 "from the host, through the published port (127.0.0.1:18084)"
for s in a b x; do log "$s.demo.localhost: $(c --resolve "$s.demo.localhost:18084:127.0.0.1" http://$s.demo.localhost:18084/page)"; done
docker run -d --name "$P-browser" --network "$P-front" --add-host "a.demo.localhost:$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-front\").IPAddress}}" "$P-gw")" --add-host "b.demo.localhost:$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-front\").IPAddress}}" "$P-gw")" --user 1000 $IMG sleep infinity >/dev/null
F=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-front\").IPAddress}}" "$P-gw"); RS="--resolve a.demo.localhost:8080:$F --resolve b.demo.localhost:8080:$F"   # curl takes every .localhost for loopback
head2 "WebSocket"
for s in a b; do log "$s: $(in_ browser node /opt/wsc.js ws://$s.demo.localhost:8080/ws 2 | tr '\n' '|')"; done
w() { in_ browser curl $RS -s -m 2 --http1.1 -o /dev/null -w '%{http_code} (exit %{exitcode})' -H "Connection: Upgrade" -H "Upgrade: websocket" -H "Sec-WebSocket-Version: 13" -H "Sec-WebSocket-Key: AAAAAAAAAAAAAAAAAAAAAA==" "$@"; }
log "b's WebSocket opened by a page of a: $(w -H "Origin: http://a.demo.localhost:8080" http://b.demo.localhost:8080/ws); by a page of b: $(w -H "Origin: http://b.demo.localhost:8080" http://b.demo.localhost:8080/ws)"
log "a form posted to b by a page of a: $(in_ browser curl $RS -s -m 3 -o /dev/null -w '%{http_code} (exit %{exitcode})' -H "Origin: http://a.demo.localhost:8080" -d x=1 http://b.demo.localhost:8080/); a picture of b in a page of a (GET, no Origin): $(in_ browser curl $RS -s -m 3 -o /dev/null -w '%{http_code} (exit %{exitcode})' -H "Referer: http://a.demo.localhost:8080/" -H "Sec-Fetch-Site: same-site" http://b.demo.localhost:8080/); a link to b followed: $(in_ browser curl $RS -s -m 3 -o /dev/null -w '%{http_code}' -H "Sec-Fetch-Site: same-site" -H "Sec-Fetch-Mode: navigate" -H "Sec-Fetch-Dest: document" http://b.demo.localhost:8080/)"
log "a request with neither header, as a program sends it: $(in_ browser curl $RS -s -m 3 -o /dev/null -w '%{http_code}' http://b.demo.localhost:8080/)"
head2 "from a's container to b's server"
log "directly: $(in_ a curl -s -m 3 -o /dev/null -w '%{http_code} (exit %{exitcode})' http://$NET.2.10:8000/); by the gateway's port with b's name: $(in_ a curl -s -m 3 -o /dev/null -w '%{http_code} (exit %{exitcode})' -H "Host: b.demo.localhost" http://gateway:8080/); its own name: $(in_ a curl -s -m 3 -o /dev/null -w '%{http_code} (exit %{exitcode})' -H "Host: a.demo.localhost" http://gateway:8080/)"
head2 "three real browsers on the host, a page of a's against b"
PW=mcr.microsoft.com/playwright:v1.66.1-noble@sha256:6e51ecafc37cbc4a35e851b5610767561f89e7f0de7d2e91032b74a24f854199
cp "$HERE/browser.mjs" "$HERE/package.json" "$WORK/pub/"; docker run -d --name "$P-pw" --network host --add-host a.demo.localhost:127.0.0.1 --add-host b.demo.localhost:127.0.0.1 -v "$WORK/pub":/ca:ro $PW sleep infinity >/dev/null
in_ pw sh -c 'mkdir /e && cp /ca/browser.mjs /ca/package.json /e && cd /e && npm install --silent >/dev/null 2>&1'
docker exec "$P-b" true; BLOG() { docker exec "$P-b" cat /tmp/log; }
trybrowsers() { for b in chromium firefox webkit; do in_ pw sh -c "cd /e && timeout 60 node browser.mjs $b $1" > "$WORK/$b" 2>&1 & done; wait $(jobs -p | tail -3); cat "$WORK"/{chromium,firefox,webkit}
  for b in chromium firefox webkit; do log "$b: what b's server got from a's page: $(BLOG | grep -- "-$b-$1" | grep -v own | sed -E "s/^[^ ]+ ([A-Z]+) .([a-z]+)-[^ ]* host=[^ ]*/\2 (\1/; s/sec-fetch-//g; s/\$/);/" | sort -u | tr '\n' ' ')"; done; }
log "with the rules"; trybrowsers rules
log "control, without the two rules"; config <(python3 - "$HERE/config.yaml" <<'P'
import sys; s = open(sys.argv[1]).read(); i = s.index("    authorization:"); print(s[:i] + s[s.index("routes:"):])
P
); sleep 1.5; trybrowsers norules
