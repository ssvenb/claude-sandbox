#!/bin/bash
# 094: the web edge: the web server and the web driver on a network of their own; the services and the sessions' pages by the gateway.
N=94; . "$(dirname "$0")/../agentgateway/stand.sh"; . "$STAND/own.sh"; head1 "094 the web edge"; NGINX=nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de; PW=mcr.microsoft.com/playwright:v1.66.1-noble@sha256:6e51ecafc37cbc4a35e851b5610767561f89e7f0de7d2e91032b74a24f854199
docker run -d --name "$P-pw" --network host -v "$HERE":/x:ro $PW sleep infinity >/dev/null; in_ pw sh -c 'mkdir /e && cp /x/browser.mjs /x/package.json /e && cd /e && npm install --silent >/dev/null 2>&1' & PWI=$!
net webserver 1; NETS+=(webserver:1); net web 7; net front 9 ""
ownall <<X
webdriver 2 -- python3 /x/web.py
demo-a 3 -- python3 -u /opt/svc.py demo-a 8000
editor-a 4 -- python3 -u /opt/svc.py editor-a 8000
demo-b 5 -- python3 -u /opt/svc.py demo-b 8000
service 8 -- python3 -u /x/service.py
X
ALIASES="--alias sandbox" gateway "${NETS[@]}"
docker network connect --alias web "$P-web" "$P-webdriver"
docker create --name "$P-webserver" --network "$P-front" -p 127.0.0.1:18094:8080 --user 1000:1000 --cap-drop ALL -v "$HERE/nginx.conf":/etc/nginx/nginx.conf:ro $NGINX >/dev/null
docker network connect --ip $NET.1.10 "$P-webserver" "$P-webserver"; docker network connect "$P-web" "$P-webserver"; docker start "$P-webserver" >/dev/null
head2 "who is on which network"; for n in front web webserver webdriver demo-a editor-a demo-b service; do log "  $n: $(docker network inspect -f '{{range .Containers}}{{.Name}} {{end}}' "$P-$n" | sed "s/$P-//g")"; done
wait $PWI; head2 "the user's browser"; in_ pw sh -c "cd /e && timeout 50 node browser.mjs"
log "  what reached demo-b and editor-a from demo-a's page: $(for c in demo-b editor-a; do docker logs "$P-$c" 2>&1 | grep -c "localhost:18094.*origin=http://demo-a\|/x[12]"; done | tr '\n' ' ')"
head2 "the boundary: who reaches what beside that"
q() { local c=$1 w=$2; shift 2; log "  $c → $w: $(in_ "$c" curl -s -m 2 -o /dev/null -w '%{http_code}' "$@")"; }
q webserver "the services' ops, by the gateway" -d x http://gateway/list -H 'Host: sandbox'; q webserver "… as x-caller: driver" -d x http://gateway/list -H 'Host: sandbox' -H 'x-caller: driver'; q webserver "the service's address" http://$NET.8.10:8000/list; q webserver "demo-a's address" http://$NET.3.10:8000/
q webdriver "the services' ops (control)" -d x http://sandbox/list; q webdriver "demo-a, by the browser's port of the gateway" -H 'Host: demo-a.localhost' http://gateway:8080/; q webdriver "demo-a's address" http://$NET.3.10:8000/
q demo-a "demo-b, by the browser's port" -H 'Host: demo-b.localhost' http://gateway:8080/; q demo-a "the web server" http://$NET.1.10:8080/; q demo-a "the web driver" http://$NET.2.10:8787/; q demo-a "the services' ops" -d x http://sandbox/list
