#!/bin/bash
# 092: the credential proxy's routes as rules of the gateway, for two runs, and what has no counterpart.
N=92; . "$(dirname "$0")/../agentgateway/stand.sh"; . "$STAND/own.sh"; export NET PYTHONDONTWRITEBYTECODE=1; ca
gen() { python3 "$HERE/generate.py" "$1" "$WORK/c" ${2:-}; chmod -R a+rX "$SECRETS"; }; export SECRETS="$WORK/secrets"
mkdir -p "$SECRETS/a" "$WORK/s"; printf REAL-login-1 > "$SECRETS/a/anthropic.minted"; openssl genrsa 2048 2>/dev/null > "$WORK/sa.key"
python3 - "$HERE/runs.json" "$WORK" <<'X'
import json, sys
runs = json.load(open(sys.argv[1])); runs["b"]["entries"]["bucket"] = {"type": "gcp-service-account", "adc": {"type": "service_account", "project_id": "p", "private_key_id": "1", "client_email": "x@p.iam.gserviceaccount.com", "client_id": "1", "token_uri": "https://google.test/token", "private_key": open(sys.argv[2] + "/sa.key").read()}}
runs["b"]["routes"].append({"name": "bucket", "upstream": "https://storage.test", "auth": {"credential": "bucket"}}); json.dump(runs, open(sys.argv[2] + "/runs.json", "w"))
X
gen "$WORK/runs.json"; cp "$WORK/c/config.yaml" "$HERE/config.yaml"; head1 "092 credential routes"
python3 -c "import json; d=json.load(open('$WORK/c/config.yaml')); print('generated:', ', '.join(f\"{r['name']} {len(json.dumps(r, indent=1).splitlines())} lines\" for r in d['routes']))"; log "the generator: $(grep -vcE '^\s*(#|$)' "$HERE/generate.py") lines"
H="api.anthropic.test llm.test shop.test login.test storage.test google.test elsewhere.test"
openssl req -newkey rsa:2048 -nodes -subj "/CN=upstream" -keyout "$WORK/s/key.pem" -out "$WORK/r" 2>/dev/null; echo "subjectAltName=$(for h in $H; do printf 'DNS:%s,' $h; done | sed 's/,$//')" > "$WORK/e"; openssl x509 -req -in "$WORK/r" -CA "$WORK/c/ca.pem" -CAkey "$WORK/c/ca.key" -days 2 -extfile "$WORK/e" -out "$WORK/s/cert.pem" 2>/dev/null; chmod -R a+rX "$WORK/s"
net out 9 ""; docker run -d --name "$P-up" --network "$P-out" $(for h in $H; do echo "--network-alias $h"; done) -v "$WORK/s":/s:ro -v "$HERE":/x:ro $IMG python3 /x/upstream.py >/dev/null
ownall <<X
agent-a 1 -- sleep infinity
demo-a 2 -- sleep infinity
agent-b 3 -- sleep infinity
agent-c 4 -- sleep infinity
X
export GWARGS="-v $SECRETS:/secrets:ro -v $WORK/pub/bundle.pem:/etc/ssl/certs/ca-certificates.crt:ro"; ALIASES="--alias credproxy" gateway "${NETS[@]}" out; rm "$HERE/config.yaml"
c() { local w=$1 who=$2; shift 2; log "  $w: $(in_ $who curl -s -m 5 -w ' %{http_code}' "$@" | tr -d '\n' | sed -E "s#Bearer ey[^\"]*#Bearer (a JWT of the gateway, cut here)#" | cut -c1-330)"; }
U=http://credproxy; J="Content-Type: application/json"
head2 "each credential type, with what the container wrote in its place"
c "a, anthropic (a provider's, from its file)" agent-a -H "Authorization: Bearer placeholder" -H "x-api-key: mine" -d x $U/anthropic/v1/messages
c "a, llm (api-key in x-api-key)" agent-a -H "Authorization: Bearer mine" -H "x-api-key: placeholder" -d x $U/llm/v1/chat
c "b, llm (its own key, as a bearer)" agent-b -d x $U/llm/v1/chat
c "a, shop (oauth2-client)" agent-a $U/shop/v1/orders; c "a, shop again" agent-a $U/shop/v1/orders
c "b, bucket (gcp-service-account, its token server a stand-in)" agent-b $U/bucket/o/1
docker logs "$P-up" 2>&1 | grep '/token"' | python3 -c "
import sys, json
for l in sys.stdin: d = json.loads(l); print('  the token server', d['host'], 'got:', d['headers'].get('content-type'), d['body'][:110])"
head2 "which container, method, path"
c "a's demo at anthropic (containers: sandbox)" demo-a -d x $U/anthropic/v1/messages; c "a's demo at llm (both)" demo-a -d x $U/llm/v1/chat; c "b at anthropic (it has no such route)" agent-b -d x $U/anthropic/v1/messages; c "c, a run without routes" agent-c -d x $U/llm/v1/chat
c "GET at llm (POST alone)" agent-a $U/llm/v1/chat; for p in /v1/chat/x /v1/chatX /v1/chat/../admin /v1/chat/%2e%2e/admin /v1/chat%2f..%2fadmin /v1/chat/%252e%252e/admin; do c "llm $p" agent-a --path-as-is -d x $U/llm$p; done
c "b, /v1/files/ allows what is below" agent-b --path-as-is $U/llm/v1/files/1; c "b, and not itself" agent-b --path-as-is $U/llm/v1/files
head2 "bodies"
c "llm, 100000 bytes" agent-a bash -c true 2>/dev/null >/dev/null; for n in 100000 100001; do log "  llm with $n bytes (maxBodyBytes 100000): $(in_ agent-a bash -c "head -c $n /dev/zero | tr '\0' x | curl -s -m 5 -o /dev/null -w '%{http_code}' --data-binary @- $U/llm/v1/chat")"; done
c "shop, rewriteUrls: the container's address in the body, the upstream's in the answer" agent-a -H "$J" -d '{"callback":"http://credproxy/shop/hook"}' $U/shop/v1/orders
log "  the upstream saw: $(docker logs "$P-up" 2>&1 | grep callback | tail -1 | python3 -c 'import sys,json; print(json.loads(sys.stdin.read())["body"])')"
for m in moved moved-here; do log "  shop /$m: $(in_ agent-a curl -s -m 5 -o /dev/null -w '%{http_code} %header{location}' $U/shop/$m)"; done; log "  elsewhere.test was asked $(docker logs "$P-up" 2>&1 | grep -c '"host": "elsewhere') times"
log "  a stream's events came $(in_ agent-a python3 -c "
import http.client,time; c=http.client.HTTPConnection('credproxy'); c.request('GET','/anthropic/v1/messages/stream'); r=c.getresponse(); print([f'{1000*(time.time()-float(l.split()[2])):.0f} ms' for l in iter(r.readline,b'') if l.startswith(b'data')], 'after they were sent')")"
head2 "a credential that changes"
T=$(now); printf REAL-login-2 > "$SECRETS/a/.n"; chmod 644 "$SECRETS/a/.n"; mv "$SECRETS/a/.n" "$SECRETS/a/anthropic.minted"; in_ agent-a bash -c "until curl -s -d x $U/anthropic/v1/messages | grep -q login-2; do sleep .03; done"; log "  a new login in the file counts after $(( $(now) - T )) ms"
head2 "one run's mistake, and the others"
bad() { python3 -c "
import json; runs = json.load(open('$WORK/runs.json')); runs['c'] = {'entries': {}, 'routes': [$1]}; json.dump(runs, open('$WORK/bad.json', 'w'))"; gen "$WORK/bad.json"; sleep 1.5
  log "  $2: run c $(in_ agent-c curl -s -m 2 -o /dev/null -w '%{http_code}' -d x $U/new/x), run a $(in_ agent-a curl -s -m 2 -o /dev/null -w '%{http_code}' -d x $U/llm/v1/chat) | the gateway: $(docker logs --since 2s "$P-gw" 2>&1 | grep -iE 'error|warn|fail' | grep -v 'request ' | tail -1 | cut -f2- | cut -c1-230)"
  docker run --rm -v "$WORK/c":/c:ro -v "$SECRETS":/secrets:ro $GWIMG -f /c/config.yaml --validate-only >"$WORK/v" 2>&1; log "    --validate-only of it: exit $?, $(tail -1 "$WORK/v" | cut -c1-150)"; }
bad '{"name": "new", "upstream": "https://llm.test"}' "run c with a good route (control)"
bad '{"name": "new", "upstream": "https://llm.test", "auth": {"provider": "x"}}' "run c whose provider has written no file yet"
docker restart -t 0 "$P-gw" >/dev/null 2>&1; sleep 1.5; log "  and if the gateway starts with that: run a $(in_ agent-a curl -s -m 2 -o /dev/null -w '%{http_code}' -d x $U/llm/v1/chat), its state: $(docker inspect -f '{{.State.Status}}' "$P-gw")"
gen "$WORK/runs.json"; docker start "$P-gw" >/dev/null; sleep 1
T=$(now); rm "$SECRETS/b/llm-key"; sleep 1.5; c "b's key file removed while it runs: b" agent-b -d x $U/llm/v1/chat; c "… and a" agent-a -d x $U/llm/v1/chat
log "  in the gateway's log, secrets: $(docker logs "$P-gw" 2>&1 | grep -cE 'REAL-|MINTED-')"
