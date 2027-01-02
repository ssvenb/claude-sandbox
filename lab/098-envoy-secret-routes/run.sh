#!/bin/bash
# 098 / C: secret routes. ./run.sh (about a minute; the 590 s silence is silence.sh, run apart). Needs Docker 28+. Writes results/run.log.
set -u; N=98; export NET=10.98; cd "$(dirname "$0")"; . ../envoy-gateway/stand.sh
SECRET="S3CR3T-$(date +%s)"; CL=1 T=8 OUT=9
fresh; head1 "098 secret routes"
cp -r certs "$CONF/certs"; chmod -R a+rX "$CONF/certs"
cable cl $CL; cable trusted $T; outbound out $OUT
# upstream `api` on the trusted net, TLS with our CA-signed cert; a second `badapi` with a self-signed cert
docker run -d --name "$P-api" --network "$P-trusted" --ip $NET.$T.10 --network-alias api --network-alias api.internal $OURS -e TLS=/c/certs/api.crt,/c/certs/api.key -v "$HERE":/c:ro $IMG python3 -u /c/up.py >/dev/null
docker run -d --name "$P-badapi" --network "$P-trusted" --ip $NET.$T.11 --network-alias badapi $OURS -e TLS=/c/certs/bad.crt,/c/certs/bad.key -v "$HERE":/c:ro $IMG python3 -u /c/up.py >/dev/null
put bootstrap.json < config/bootstrap.json
echo "{\"secret\":\"$SECRET\",\"allowMethods\":[\"GET\",\"POST\"],\"allowPaths\":[\"/v1/data\",\"/v1/items\"]}" | python3 gen.py "$CONF"
ENVOY_ARGS="" ; docker create --name "$P-envoy" --network "$P-cl" --ip $NET.$CL.2 $OURS -v "$CONF":/etc/envoy/conf:ro "$ENVOY" -c /etc/envoy/conf/bootstrap.json --concurrency 2 --drain-time-s 5 --log-level info >/dev/null
docker network connect --ip $NET.$T.2 "$P-trusted" "$P-envoy"; docker network connect --ip $NET.$OUT.2 "$P-out" "$P-envoy"
docker start "$P-envoy" >/dev/null
docker run -d --name "$P-cl" --network "$P-cl" --ip $NET.$CL.3 $OURS -v "$HERE":/c:ro $IMG sleep infinity >/dev/null
cx() { docker exec "$P-cl" curl -s "$@"; }
ok() { [ "$(cx -o /dev/null -w '%{http_code}' -H 'Host: demo.gateway' http://$NET.$CL.2/v1/data)" = 200 ]; }
for i in $(seq 40); do ok && break; sleep 0.3; done

head2 "the happy path, and what the upstream saw"
log "  GET /v1/data: $(cx -o /dev/null -w 'http %{http_code}' -H 'Host: demo.gateway' http://$NET.$CL.2/v1/data)"
log "  upstream saw: $(docker logs "$P-api" 2>&1 | tail -1)"

head2 "the client's own Authorization and Host do not get through (GATE-09)"
cx -o /dev/null -H 'Host: demo.gateway' -H "Authorization: Bearer CLIENT-TOKEN-NOPE" -H 'X-Secret: CLIENT-X' "http://$NET.$CL.2/v1/data?tag=creds" >/dev/null
L=$(docker logs "$P-api" 2>&1 | grep 'creds' | tail -1); [ -z "$L" ] && L=$(docker logs "$P-api" 2>&1 | tail -1)
log "  $(echo "$L" | SECRET="$SECRET" python3 -I -c 'import sys,json,os; d=json.loads(sys.stdin.read()); a=d["authorization"] or ""; print("upstream Authorization == the route secret:", a=="Bearer "+os.environ["SECRET"], "(client token gone:", "CLIENT-TOKEN-NOPE" not in a, "); host=", d["host"], "; client X-Secret reached upstream:", d["x-secret"] is not None)')"

head2 "methods and paths outside the lists give 403 (UPX-16)"
for t in "GET /v1/data" "POST /v1/data" "PUT /v1/data" "DELETE /v1/data" "GET /v1/items" "GET /v1/secret" "GET /other"; do
  m=${t% *}; p=${t#* }; log "  $t -> $(cx -o /dev/null -w '%{http_code}' -X $m -H 'Host: demo.gateway' http://$NET.$CL.2$p)"; done

head2 "'.', '..', '//' and escaped slashes cannot get around the paths (UPX-19)"
for p in "/v1/items/../data" "/v1/data/../../v1/secret" "/v1//data" "/v1/./secret" "/v1/secret/..%2f..%2fdata" "/v1%2Fdata" "/v1/data%2f..%2f..%2fsecret"; do
  log "  $p -> $(cx -o /dev/null -w '%{http_code}' --path-as-is -H 'Host: demo.gateway' "http://$NET.$CL.2$p")"; done

head2 "no valid secret gives 503 (UPX-34), and a happy request in between is 200"
echo '{"secret":null,"allowMethods":["GET","POST"],"allowPaths":["/v1/data","/v1/items"]}' | python3 gen.py "$CONF"; sleep 1.5
log "  with no secret: GET /v1/data -> $(cx -o /dev/null -w '%{http_code}' -H 'Host: demo.gateway' http://$NET.$CL.2/v1/data) (expect 503); a denied path -> $(cx -o /dev/null -w '%{http_code}' -H 'Host: demo.gateway' http://$NET.$CL.2/v1/secret) (expect 503)"
echo "{\"secret\":\"$SECRET\",\"allowMethods\":[\"GET\",\"POST\"],\"allowPaths\":[\"/v1/data\",\"/v1/items\"]}" | python3 gen.py "$CONF"; sleep 1.5
log "  secret back: GET /v1/data -> $(cx -o /dev/null -w '%{http_code}' -H 'Host: demo.gateway' http://$NET.$CL.2/v1/data)"

head2 "an upstream redirect is handed back as it is, not followed (UPX-21)"
log "  GET /redirect... wait, not in allowPaths; add it"; echo "{\"secret\":\"$SECRET\",\"allowMethods\":[\"GET\"],\"allowPaths\":[\"/v1/data\",\"/redirect\"]}" | python3 gen.py "$CONF"; sleep 1.2
log "  GET /redirect -> $(cx -o /dev/null -w 'code %{http_code} location %header{location}' -H 'Host: demo.gateway' http://$NET.$CL.2/redirect)"
echo "{\"secret\":\"$SECRET\",\"allowMethods\":[\"GET\",\"POST\"],\"allowPaths\":[\"/v1/data\",\"/v1/items\"]}" | python3 gen.py "$CONF"; sleep 1

head2 "checked TLS: an upstream whose certificate our CA did not sign is refused"
python3 - "$CONF" <<'PY'
import json,sys,os,tempfile
b=json.load(open("config/bootstrap.json"))
b["static_resources"]["clusters"][0]["load_assignment"]["cluster_name"]="api"
b["static_resources"]["clusters"][0]["load_assignment"]["endpoints"][0]["lb_endpoints"][0]["endpoint"]["address"]["socket_address"]["address"]="badapi"
open(os.path.join(sys.argv[1],"bootstrap-bad.json"),"w").write(json.dumps(b))
PY
docker run -d --name "$P-envoyb" --network "$P-trusted" --ip $NET.$T.9 $OURS -v "$CONF":/etc/envoy/conf:ro "$ENVOY" -c /etc/envoy/conf/bootstrap-bad.json --log-level error >/dev/null
sleep 3; log "  GET /v1/data to the bad-cert upstream -> $(docker run --rm --network "$P-trusted" $IMG curl -s -m5 -o /dev/null -w '%{http_code}' -H 'Host: demo.gateway' http://$NET.$T.9/v1/data) (expect 503, TLS refused)"
log "  bad-cert Envoy's reason: $(docker logs "$P-envoyb" 2>&1 | grep -io 'TLS_error[^"]*\|certificate verify failed\|upstream connect error[^"]*' | head -1)"

head2 "all of it also works through an outbound HTTP proxy (the gateway in proxy-form)"
log "  proxy-form GET /v1/data -> $(cx -o /dev/null -w '%{http_code}' -x http://$NET.$CL.2:80 http://demo.gateway/v1/data)"
log "  proxy-form PUT /v1/data -> $(cx -o /dev/null -w '%{http_code}' -x http://$NET.$CL.2:80 -X PUT http://demo.gateway/v1/data) (expect 403)"
log "  proxy-form traversal /v1/items/../secret -> $(cx -o /dev/null -w '%{http_code}' --path-as-is -x http://$NET.$CL.2:80 http://demo.gateway/v1/items/../secret) (expect 403)"

head2 "the secret is replaced during a streamed answer, without ending it (CPX-11 + AUTH-48)"
docker exec -d "$P-cl" sh -c "curl -sN -H 'Host: demo.gateway' 'http://$NET.$CL.2/v1/data?stream=1&n=300&every=0.2' > /tmp/stream.out 2>&1"
sleep 1.5; before=$(docker exec "$P-cl" sh -c 'wc -l < /tmp/stream.out')
SECRET2="ROTATED-$(date +%s)"; echo "{\"secret\":\"$SECRET2\",\"allowMethods\":[\"GET\",\"POST\"],\"allowPaths\":[\"/v1/data\",\"/v1/items\"]}" | python3 gen.py "$CONF"
sleep 2; mid=$(docker exec "$P-cl" sh -c 'wc -l < /tmp/stream.out'); sleep 1.5; after=$(docker exec "$P-cl" sh -c 'wc -l < /tmp/stream.out')
log "  stream lines: $before before the rotation, $mid just after, $after later (growing, unbroken = not ended)"
log "  a fresh request after the rotation carries the NEW secret: $(cx -o /dev/null -H 'Host: demo.gateway' "http://$NET.$CL.2/v1/data?tag=afterrot" >/dev/null; docker logs "$P-api" 2>&1 | grep afterrot | tail -1 | SECRET2="$SECRET2" python3 -I -c 'import sys,json,os; d=json.loads(sys.stdin.read()); print(d["authorization"]=="Bearer "+os.environ["SECRET2"])')"
docker exec "$P-cl" sh -c 'pkill -f stream.out 2>/dev/null; kill %1 2>/dev/null' 2>/dev/null || true
echo "{\"secret\":\"$SECRET\",\"allowMethods\":[\"GET\",\"POST\"],\"allowPaths\":[\"/v1/data\",\"/v1/items\"]}" | python3 gen.py "$CONF"; sleep 1.2

head2 "the secret is in no answer to the client and in no log"
bodies=$(for p in /v1/data /v1/secret /redirect; do cx -H 'Host: demo.gateway' "http://$NET.$CL.2$p"; cx -D - -o /dev/null -H 'Host: demo.gateway' "http://$NET.$CL.2$p"; done; docker exec "$P-cl" cat /tmp/stream.out 2>/dev/null)
echo "$bodies" | grep -Eq "$SECRET|${SECRET2:-__none__}" && log "  LEAK: a secret is in a client answer" || log "  no client answer (body, headers or stream) carried either secret"
docker logs "$P-envoy" 2>&1 | grep -Eq "$SECRET|${SECRET2:-__none__}" && log "  LEAK: a secret is in Envoy's log" || log "  Envoy's log ($(docker logs "$P-envoy" 2>&1 | wc -l) lines) carries neither secret"
log "done."
