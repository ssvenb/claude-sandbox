#!/bin/bash
# 097 / B: changing rules while Envoy runs. RUNS x CABLES cables (default 20x4), each holding a WebSocket, a stream and a raw TCP.
# Needs Docker 28+. Heavy: ~3 min. SMALL=1 for 3x2. Writes results/run.log. KEEP=1 leaves it standing.
set -u; N=97; export NET=10.97; cd "$(dirname "$0")"; . ../envoy-gateway/stand.sh
RUNS=${RUNS:-20}; CABLES=${CABLES:-4}; [ -n "${SMALL:-}" ] && { RUNS=3; CABLES=2; }
fresh; head1 "097 changing rules while it runs: $RUNS runs x $CABLES cables"
T=200 OUT=201 NEWCELL=100
# networks in parallel
seq 0 $((RUNS*CABLES-1)) | xargs -P8 -I{} docker network create --internal --ipv6=false -o com.docker.network.bridge.gateway_mode_ipv4=isolated -o com.docker.network.bridge.gateway_mode_ipv6=isolated --subnet 10.97.{}.0/28 "$P-c{}" >/dev/null
cable trusted $T; outbound out $OUT
service hub trusted $T.10 -e SAY=HUB -e TCP=5432:HUB-RAW
put bootstrap.yaml < config/bootstrap.yaml; cp config/clusters.json "$CONF/clusters.json"
python3 state.py $RUNS $CABLES | python3 gen.py "$CONF"
# Envoy: create on trusted+out, connect every cable (before start), then start.
docker create --name "$P-envoy" --network "$P-trusted" --ip $NET.$T.2 $OURS ${ENVOY_ARGS:-} -v "$CONF":/etc/envoy/conf:ro "$ENVOY" -c /etc/envoy/conf/bootstrap.yaml --concurrency ${WORKERS:-2} --drain-time-s ${DRAIN:-5} --log-level ${LEVEL:-warning} >/dev/null
docker network connect --ip $NET.$OUT.2 "$P-out" "$P-envoy"
for k in $(seq 0 $((RUNS*CABLES-1))); do docker network connect --ip 10.97.$k.2 "$P-c$k" "$P-envoy"; done
log "connected Envoy to $((RUNS*CABLES)) cables + trusted + out"; docker start "$P-envoy" >/dev/null
# idle CPU/mem before any client
sleep 3; log "idle (no clients): $(docker stats --no-stream --format 'cpu {{.CPUPerc}} mem {{.MemUsage}}' "$P-envoy")"
# clients in parallel: one per cable, holding WS + stream + raw
for k in $(seq 0 $((RUNS*CABLES-1))); do r=$((k/CABLES)); c=$((k%CABLES)); echo "$k r${r}c${c}"; done | \
  xargs -P8 -n2 sh -c 'docker run -d --name "'"$P"'-cl$0" --network "'"$P"'-c$0" --ip 10.97.$0.3 '"$OURS"' -v "'"$STAND"'":/s:ro -v "'"$HERE"'":/x:ro '"$IMG"' python3 -u /x/holder.py 10.97.$0.2 $1 >/dev/null'
sleep 6
tot=$((RUNS*CABLES)); op=$(for k in $(seq 0 $((tot-1))); do docker logs "$P-cl$k" 2>&1; done | grep -c '"ev": "open"')
log "clients: $tot cables, $op of $((tot*3)) connections open"
log "loaded (240 light connections): $(docker stats --no-stream --format 'cpu {{.CPUPerc}} mem {{.MemUsage}}' "$P-envoy")"
mark() { for k in $(seq 0 $((tot-1))); do docker exec "$P-cl$k" sh -c 'echo MARK $(date +%s.%N)' ; done >/dev/null 2>&1; }  # not used; we count closes by timestamp
closes_since() { local ts=$1 exclude=$2; for k in $(seq 0 $((tot-1))); do [ "$k" = "$exclude" ] && continue; docker logs "$P-cl$k" 2>&1; done | python3 -I -c "import sys,json; print(sum(1 for l in sys.stdin if (d:=json.loads(l)) and d['ev']=='close' and d['detail']!='ended' and d['t']>$ts))"; }

head2 "change one run's rules 50 times (run 0, its 4 cables: toggle http allow/deny)"
t0=$(date +%s.%N); bad=0; maxlag=0
for i in $(seq 1 50); do
  want=$([ $((i%2)) -eq 0 ] && echo allow || echo deny)
  DENY=$([ "$want" = deny ] && echo "r0c0,r0c1,r0c2,r0c3" || echo "") python3 state.py $RUNS $CABLES | python3 gen.py "$CONF"
  exp=$([ "$want" = deny ] && echo 403 || echo 200); s=$(date +%s.%N)
  for j in $(seq 30); do r=$(docker exec "$P-cl0" curl -s -m2 -o /dev/null -w '%{http_code}' -H 'Host: hub' http://10.97.0.2/x); [ "$r" = "$exp" ] && break; sleep 0.1; done
  lag=$(python3 -I -c "print(round($(date +%s.%N)-$s,2))"); [ "$r" = "$exp" ] || bad=$((bad+1)); python3 -I -c "exit(0 if $lag<=$maxlag else 1)" || maxlag=$lag
done
log "  50 changes: $((50-bad)) took effect, max lag ${maxlag}s (goal <=2s); unrelated closes meanwhile: $(closes_since $t0 0)"

head2 "attach a new cable while Envoy runs, then give it a rule"
docker network create --internal --ipv6=false -o com.docker.network.bridge.gateway_mode_ipv4=isolated -o com.docker.network.bridge.gateway_mode_ipv6=isolated --subnet 10.97.$NEWCELL.0/28 "$P-c$NEWCELL" >/dev/null
docker network connect --ip 10.97.$NEWCELL.2 "$P-c$NEWCELL" "$P-envoy"
docker run -d --name "$P-clnew" --network "$P-c$NEWCELL" --ip 10.97.$NEWCELL.3 $OURS -v "$STAND":/s:ro -v "$HERE":/x:ro $IMG python3 -u /x/holder.py 10.97.$NEWCELL.2 new >/dev/null
s=$(date +%s.%N); python3 state.py $RUNS $CABLES "new:$NEWCELL" | python3 gen.py "$CONF"
for j in $(seq 40); do r=$(docker exec "$P-clnew" curl -s -m2 -o /dev/null -w '%{http_code}' -H 'Host: hub' http://10.97.$NEWCELL.2/x 2>/dev/null); [ "$r" = 200 ] && break; sleep 0.1; done
rlag=$(python3 -I -c "print(round($(date +%s.%N)-$s,2))"); sleep 3
log "  new cable reachable after ${rlag}s (code $r); its client's connections now open: $(docker logs "$P-clnew" 2>&1 | grep -c '"ev": "open"') of 3"

head2 "remove a run (run 1): take out its rules, let Envoy close, then remove its cables (the 096 order)"
R1=$CABLES; R1END=$((2*CABLES-1)); NC=$((CABLES*3)); t1=$(date +%s.%N)
ONLY=$(seq -s, 0 $((RUNS-1)) | sed 's/\b1\b//;s/,,/,/;s/^,//;s/,$//') python3 state.py $RUNS $CABLES "new:$NEWCELL" | python3 gen.py "$CONF"
for w in $(seq 14); do sleep 1; ended=$(for k in $(seq $R1 $R1END); do docker logs "$P-cl$k" 2>&1; done | grep -c '"ev": "close"'); [ "$ended" -ge "$NC" ] && break; done
# exact per type: the latest close of each kind among run 1's clients, minus the removal instant t1
read durs lastdur < <(for k in $(seq $R1 $R1END); do docker logs "$P-cl$k" 2>&1; done | python3 -I -c "
import sys,json,collections
m=collections.defaultdict(list)
for l in sys.stdin:
 d=json.loads(l)
 if d['ev']=='close' and d['detail']!='ended': m[d['what']].append(d['t'])
by={k:round(max(v)-$t1,2) for k,v in m.items()}
print(' '.join(f'{k}={v}s' for k,v in sorted(by.items())), (max(by.values()) if by else 'none'))")
log "  run 1's $NC connections: $ended ended; by type: $durs; the last ended ${lastdur}s after the rule change (goal <=10s), cable still attached"
for k in $(seq $R1 $R1END); do docker network disconnect -f "$P-c$k" "$P-envoy" 2>/dev/null; docker network rm "$P-c$k" >/dev/null 2>&1; done
# unrelated = all cables except run 1's; count closes not caused by the removal
unrel=0; for k in $(seq 0 $((tot-1))); do { [ "$k" -ge "$R1" ] && [ "$k" -le "$R1END" ]; } && continue; unrel=$((unrel + $(docker logs "$P-cl$k" 2>&1 | python3 -I -c "import sys,json; print(sum(1 for l in sys.stdin if (d:=json.loads(l))['ev']=='close' and d['detail']!='ended' and d['t']>$t1))"))); done
log "  unrelated closes during the removal: $unrel (all runs but run 1, and the new cable)"

head2 "a wrong file leaves the old rules in force"
s=$(date +%s.%N); BAD=1 python3 state.py $RUNS $CABLES "new:$NEWCELL" | python3 gen.py "$CONF"; sleep 3
UK=$(( (RUNS-1)*CABLES )); UIP=10.97.$UK.2   # an unrelated, still-present cable (the last run's first)
log "  after a broken listeners.json: the last run still reachable? $(docker exec "$P-cl$UK" curl -s -m2 -o /dev/null -w '%{http_code}' -H 'Host: hub' http://$UIP/x); Envoy update failures: $(docker logs "$P-envoy" 2>&1 | grep -ci 'update failure'); unrelated closes since: $(closes_since $s -1 | tr -d ' ')"
python3 state.py $RUNS $CABLES "new:$NEWCELL" | python3 gen.py "$CONF"; sleep 1

head2 "final memory and idle CPU (after letting it settle)"
log "  $(docker stats --no-stream --format 'cpu {{.CPUPerc}} mem {{.MemUsage}}' "$P-envoy") with $((tot*3)) connections"
log "done."
