#!/bin/bash
# 098 CPX-11: a stream with 590 s of silence survives (stream_idle_timeout 700 s; route timeout 0). ~10 min. Writes results/silence.log.
set -u; N=98; export NET=10.98; cd "$(dirname "$0")"; LOG=$PWD/results/silence.log; : > "$LOG"
. ../envoy-gateway/stand.sh; SECRET="SILENCE-$(date +%s)"; CL=1 T=8 OUT=9
# reuse a running stand if present, else build a minimal one
if ! docker ps --format '{{.Names}}' | grep -q "^$P-envoy$"; then
  fresh; cp -r certs "$CONF/certs"; chmod -R a+rX "$CONF/certs"; chmod 644 certs/*.key
  cable cl $CL; cable trusted $T; outbound out $OUT
  docker run -d --name "$P-api" --network "$P-trusted" --ip $NET.$T.10 --network-alias api --network-alias api.internal $OURS -e TLS=/c/certs/api.crt,/c/certs/api.key -v "$HERE":/c:ro $IMG python3 -u /c/up.py >/dev/null
  put bootstrap.json < config/bootstrap.json
  echo "{\"secret\":\"$SECRET\",\"allowMethods\":[\"GET\"],\"allowPaths\":[\"/v1/data\"]}" | python3 gen.py "$CONF"
  docker create --name "$P-envoy" --network "$P-cl" --ip $NET.$CL.2 $OURS -v "$CONF":/etc/envoy/conf:ro "$ENVOY" -c /etc/envoy/conf/bootstrap.json --log-level warning >/dev/null
  docker network connect --ip $NET.$T.2 "$P-trusted" "$P-envoy"; docker start "$P-envoy" >/dev/null
  docker run -d --name "$P-cl" --network "$P-cl" --ip $NET.$CL.3 $OURS -v "$HERE":/c:ro $IMG sleep infinity >/dev/null
  sleep 3
fi
head1 "098 CPX-11: a 590 s silent stream"
S=$(date +%s)
# upstream sends headers, then is silent 590 s, then one line, then ends. Envoy must not cut before 600 s.
docker exec "$P-cl" sh -c "curl -sN -m 640 -w 'HTTP %{http_code} total %{time_total}s\n' -H 'Host: demo.gateway' 'http://$NET.$CL.2/v1/data?stream=1&quiet=590&n=2&every=1' > /tmp/silence.out 2>&1" &
pid=$!
for t in 120 300 480 590 610; do sleep $(( t - ($(date +%s) - S) )) 2>/dev/null || true; alive=$(docker exec "$P-cl" sh -c 'kill -0 $(pgrep -f curl) 2>/dev/null && echo yes || echo no' 2>/dev/null); log "  at ~${t}s: curl still connected = $alive; bytes so far = $(docker exec "$P-cl" sh -c 'wc -c < /tmp/silence.out 2>/dev/null')"; done
wait $pid 2>/dev/null
log "  result: $(docker exec "$P-cl" cat /tmp/silence.out 2>&1 | tr '\n' ' ')"
log "  Envoy logged a stream/idle timeout? $(docker logs "$P-envoy" 2>&1 | grep -ic 'stream_idle\|stream timeout\|idle timeout')"
