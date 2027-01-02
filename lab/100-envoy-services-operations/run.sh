#!/bin/bash
# 100 / E: services and operations. ./run.sh (about a minute). Needs Docker 28+. Writes results/run.log.
set -u; N=100; export NET=10.100; cd "$(dirname "$0")"; . ../envoy-gateway/stand.sh
A=1 T=8
fresh; head1 "100 services and operations"
cable callerA $A; cable trusted $T
docker run -d --name "$P-svc" --network "$P-trusted" --ip $NET.$T.10 --network-alias svc $OURS -e NAME=svc -e TCP=9000:RAW -v "$STAND":/s:ro $IMG python3 -u /s/svc.py >/dev/null
python3 gen.py "$CONF" '{"callerA":"10.100.1.0"}'; put bootstrap.json < config/bootstrap.json
docker create --name "$P-envoy" --network "$P-callerA" --ip $NET.$A.2 $OURS -v "$CONF":/etc/envoy/conf:ro "$ENVOY" -c /etc/envoy/conf/bootstrap.json --concurrency 2 --log-level warning >/dev/null
docker network connect --ip $NET.$T.2 "$P-trusted" "$P-envoy"; docker start "$P-envoy" >/dev/null
docker run -d --name "$P-cl" --network "$P-callerA" --ip $NET.$A.3 $OURS -v "$STAND":/s:ro -v "$HERE":/c:ro $IMG sleep infinity >/dev/null
cl() { docker exec "$P-cl" sh -c "$1"; }
for i in $(seq 40); do [ "$(cl "curl -s -o /dev/null -w '%{http_code}' -H 'Host: svc' http://$NET.$A.2/v1/status")" = 200 ] && break; sleep 0.3; done

head2 "an operation that is not listed gives 403"
for p in /v1/run /v1/status /ws /upload /v1/delete /admin /v1/run/../secret; do
  log "  $p -> $(cl "curl -s -o /dev/null -w '%{http_code}' --path-as-is -H 'Host: svc' http://$NET.$A.2$p")"; done

head2 "a caller's own copy of the caller header is replaced (the service is told who calls)"
cl "curl -s -H 'Host: svc' -H 'x-caller: forged-by-client' http://$NET.$A.2/v1/status?tag=ca >/dev/null"
log "  service saw x-caller = $(docker logs "$P-svc" 2>&1 | grep 'ca' | tail -1 | python3 -I -c 'import sys,json; d=json.loads(sys.stdin.read()); print([v for k,v in d["headers"] if k.lower()=="x-caller"])' 2>/dev/null) (client sent 'forged-by-client')"

head2 "a WebSocket terminal works"
log "  $(cl "python3 /c/wsterm.py $NET.$A.2 2>&1" | tail -2 | tr '\n' ' ')"

head2 "a 64 MiB upload works"
log "  $(cl "head -c 67108864 /dev/zero | curl -s -H 'Host: svc' --data-binary @- -o - -w ' -> %{http_code}' http://$NET.$A.2/upload | python3 -I -c 'import sys; print(sys.stdin.read().strip())'")"

head2 "added latency (one keep-alive connection, 2000 requests): median and p95 (goal median < 2 ms)"
GW=$(cl "python3 /c/lat.py $NET.$A.2 80 /v1/status 2000")
DIR=$(docker run --rm --network "$P-trusted" -v "$HERE":/c:ro $IMG python3 /c/lat.py $NET.$T.10 80 /v1/status 2000)
log "  via the gateway : $GW"
log "  direct to svc   : $DIR"
log "  added latency (median gateway - median direct): $(python3 -I -c "import re; g=float(re.search(r'median=([\d.]+)', '''$GW''')[1]); d=float(re.search(r'median=([\d.]+)', '''$DIR''')[1]); print(round(g-d,3),'ms')")"

head2 "1 GiB through a raw connection (goal under 10 s)"
log "  $(cl "python3 /c/raw1g.py $NET.$A.2 9000")"
log "done."
