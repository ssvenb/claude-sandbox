#!/bin/bash
# 101 / F: secrets by asking (ext_authz). ./run.sh (about 90 s incl. the latency run). Needs Docker 28+. Writes results/run.log.
set -u; N=101; export NET=10.101; cd "$(dirname "$0")"; . ../envoy-gateway/stand.sh
A=1 B=2 T=8 OUT=9
fresh; head1 "101 secrets by asking (ext_authz)"
cp -r certs "$CONF/certs"; chmod -R a+rX "$CONF/certs"; mkdir -p "$CONF/state"; chmod 777 "$CONF/state"
setsec() { echo "$1" > "$CONF/.s.json"; mv "$CONF/.s.json" "$CONF/state/secrets.json"; chmod 644 "$CONF/state/secrets.json"; }
setsec '{"callerA/demo":"SEC-A-1","callerB/demo":"SEC-B-1"}'
cable callerA $A; cable callerB $B; cable trusted $T; outbound out $OUT
docker run -d --name "$P-api" --network "$P-trusted" --ip $NET.$T.10 --network-alias api --network-alias api.internal $OURS -e TLS=/c/certs/api.crt,/c/certs/api.key -v "$HERE":/c:ro $IMG python3 -u /c/up.py >/dev/null
start_tokens() { docker rm -f "$P-tokens" >/dev/null 2>&1; docker run -d --name "$P-tokens" --network "$P-trusted" --ip $NET.$T.11 --network-alias tokens $OURS -e MODE="${1:-normal}" -v "$HERE":/c:ro -v "$CONF/state":/state:ro $IMG python3 -u /c/tokens.py >/dev/null; }
start_tokens normal
put bootstrap.json < config/bootstrap.json
python3 gen.py "$CONF" '{"callerA":"10.101.1.0","callerB":"10.101.2.0"}'
docker create --name "$P-envoy" --network "$P-callerA" --ip $NET.$A.2 $OURS -v "$CONF":/etc/envoy/conf:ro "$ENVOY" -c /etc/envoy/conf/bootstrap.json --concurrency 2 --log-level info >/dev/null
docker network connect --ip $NET.$B.2 "$P-callerB" "$P-envoy"; docker network connect --ip $NET.$T.2 "$P-trusted" "$P-envoy"; docker network connect --ip $NET.$OUT.2 "$P-out" "$P-envoy"
docker start "$P-envoy" >/dev/null
docker run -d --name "$P-clA" --network "$P-callerA" --ip $NET.$A.3 $OURS -v "$HERE":/c:ro $IMG sleep infinity >/dev/null
docker run -d --name "$P-clB" --network "$P-callerB" --ip $NET.$B.3 $OURS -v "$HERE":/c:ro $IMG sleep infinity >/dev/null
cxA() { docker exec "$P-clA" curl -s "$@"; }; cxB() { docker exec "$P-clB" curl -s "$@"; }
tok() { docker logs "$P-tokens" 2>&1 | grep '"caller"' | tail -1; }; apilog() { docker logs "$P-api" 2>&1 | tail -1; }
for i in $(seq 40); do [ "$(cxA -o /dev/null -w '%{http_code}' -H 'Host: demo.gateway' http://$NET.$A.2/v1/data)" = 200 ] && break; sleep 0.3; done

head2 "the caller and route told to the service are Envoy's own, whatever the client sends"
cxA -o /dev/null -H 'Host: demo.gateway' -H 'x-caller: callerB' -H 'x-client-caller: i-am-B' -H 'x-route: other' "http://$NET.$A.2/v1/data" >/dev/null; sleep .3
log "  from cable A (client lied: x-caller callerB, x-route other): service was told $(tok | python3 -I -c 'import sys,json; d=json.loads(sys.stdin.read()); print("caller="+d["caller"],"route="+d["route"],"| client x-caller reached service:",d["client_x_caller"])'); upstream Authorization = $(apilog | python3 -I -c 'import sys,json; print(json.loads(sys.stdin.read())["authorization"])')"
cxB -o /dev/null -H 'Host: demo.gateway' -H 'x-caller: callerA' "http://$NET.$B.2/v1/items" >/dev/null; sleep .3
log "  from cable B (client lied: x-caller callerA): service was told $(tok | python3 -I -c 'import sys,json; d=json.loads(sys.stdin.read()); print("caller="+d["caller"],"route="+d["route"])'); upstream Authorization = $(apilog | python3 -I -c 'import sys,json; print(json.loads(sys.stdin.read())["authorization"])')"

head2 "the client never sees the secret nor anything else the service answers"
body=$(cxA -D - -H 'Host: demo.gateway' "http://$NET.$A.2/v1/data"); echo "$body" | grep -Eq 'SEC-A-1|Bearer' && log "  LEAK: secret in the client's answer" || log "  the client's answer carries no secret and nothing from the authz service (body: $(echo "$body" | tail -1))"

head2 "methods and paths are still checked by Envoy, before the service is asked"
n0=$(docker logs "$P-tokens" 2>&1 | grep -c '"caller"')
log "  PUT /v1/data -> $(cxA -o /dev/null -w '%{http_code}' -X PUT -H 'Host: demo.gateway' http://$NET.$A.2/v1/data) (403); GET /v1/secret -> $(cxA -o /dev/null -w '%{http_code}' -H 'Host: demo.gateway' http://$NET.$A.2/v1/secret) (403); escaped slash -> $(cxA -o /dev/null -w '%{http_code}' --path-as-is -H 'Host: demo.gateway' http://$NET.$A.2/v1%2Fdata) (400)"
n1=$(docker logs "$P-tokens" 2>&1 | grep -c '"caller"'); log "  authz-service calls during those 3 denied requests: $((n1-n0)) (expect 0)"

head2 "a changed secret counts for the very next request, while a streamed answer goes on"
docker exec -d "$P-clA" sh -c "curl -sN -H 'Host: demo.gateway' 'http://$NET.$A.2/v1/data?stream=1&n=300&every=0.2' > /tmp/s.out 2>&1"; sleep 1.2; b=$(docker exec "$P-clA" sh -c 'wc -l < /tmp/s.out')
setsec '{"callerA/demo":"SEC-A-2","callerB/demo":"SEC-B-1"}'
cxA -o /dev/null -H 'Host: demo.gateway' "http://$NET.$A.2/v1/items" >/dev/null; sleep .3; nsec=$(apilog | python3 -I -c 'import sys,json; print(json.loads(sys.stdin.read())["authorization"])')
sleep 1; a=$(docker exec "$P-clA" sh -c 'wc -l < /tmp/s.out'); docker exec "$P-clA" pkill -f s.out 2>/dev/null || true
log "  next request after the change used: $nsec (expect Bearer SEC-A-2); the ongoing stream grew $b -> $a lines, unbroken"

head2 "service down / slow (10 s) / nonsense: refused, never sent on without the secret or with an old one"
up0=$(docker logs "$P-api" 2>&1 | grep -c '"method"')
start_tokens down;     sleep 1; log "  tokens DOWN: -> $(cxA -o /dev/null -w '%{http_code}' -m 5 -H 'Host: demo.gateway' http://$NET.$A.2/v1/data) (expect 503)"
start_tokens slow;     sleep 1; s=$(date +%s.%N); c=$(cxA -o /dev/null -w '%{http_code}' -m 15 -H 'Host: demo.gateway' http://$NET.$A.2/v1/data); log "  tokens SLOW(10s): -> $c after $(python3 -I -c "print(round($(date +%s.%N)-$s,1))")s (expect 503 at ~2 s, the ext_authz timeout)"
start_tokens nonsense; sleep 1; log "  tokens NONSENSE(200, no secret header): -> $(cxA -o /dev/null -w '%{http_code}' -m 5 -H 'Host: demo.gateway' http://$NET.$A.2/v1/data)"
up1=$(docker logs "$P-api" 2>&1 | grep -c '"method"'); log "  upstream requests during down/slow/nonsense: $((up1-up0)) (expect 0: never sent on)"
start_tokens normal; sleep 3; log "  tokens back: -> $(cxA -o /dev/null -w '%{http_code}' -H 'Host: demo.gateway' http://$NET.$A.2/v1/data)"

head2 "added latency: 20 clients x 10 req/s for ~5 s, median and p95 (goal median < 5 ms)"
docker cp "$HERE/lat.py" "$P-clA:/tmp/lat.py" 2>/dev/null || docker exec -i "$P-clA" sh -c 'cat > /tmp/lat.py' < "$HERE/lat.py"
log "  via the gateway (ext_authz on every request): $(docker exec "$P-clA" python3 /tmp/lat.py http://$NET.$A.2/v1/data demo.gateway 20 10 5)"
log "  straight to the upstream over TLS, no gateway (baseline): $(docker run --rm --network "$P-trusted" -v "$HERE":/c:ro $IMG python3 /c/lat.py https://api.internal/v1/data - 20 10 5 insecure)"
head2 "the secret is in no log"
for c in envoy tokens; do docker logs "$P-$c" 2>&1 | grep -Eq 'SEC-A-|SEC-B-' && log "  LEAK in $c log" || log "  $P-$c log carries no secret"; done
log "done."
