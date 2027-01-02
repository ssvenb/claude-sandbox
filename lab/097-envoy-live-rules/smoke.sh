#!/bin/bash
set -u; N=97; export NET=10.97; cd "$(dirname "$0")"; LOG=/tmp/smoke97.log; . ../envoy-gateway/stand.sh
fresh; head1 "097 smoke: reload mechanics at 3 cables"
cable a 1; cable b 2; cable c 3; cable trusted 8; outbound out 9
service hub trusted 8.10 -e SAY=HUB -e TCP=5432:HUB-RAW
put bootstrap.yaml < config/bootstrap.yaml; cp config/clusters.json "$CONF/clusters.json"
echo '{"cables":{"a":{"subnet":"10.97.1.0","http":true,"raw":true},"b":{"subnet":"10.97.2.0","http":true,"raw":true},"c":{"subnet":"10.97.3.0","http":true,"raw":true}}}' | python3 gen.py "$CONF"
envoy a=1.2 b=2.2 c=3.2 trusted=8.2 out=9.2
for x in a b c; do docker run -d --name "$P-$x" --network "$P-$x" --ip "$NET.${x/a/1}" 2>/dev/null; done
# clients: root not needed; plain user is fine. Each on its cable, holding the three connections.
k=0; for x in a b c; do k=$((k+1)); docker run -d --name "$P-cl$x" --network "$P-$x" --ip "$NET.$k.3" $OURS -v "$STAND":/s:ro -v "$HERE":/x:ro $IMG python3 -u /x/holder.py "$NET.$k.2" "$x" >/dev/null; done
sleep 4
log "opens so far:"; for x in a b c; do log "  $x: $(docker logs "$P-cl$x" 2>&1 | grep -c '"ev": "open"') of 3 open"; done
head2 "change cable a's rule: http allow -> deny, time to take effect"
T0=$(date +%s.%N)
echo '{"cables":{"a":{"subnet":"10.97.1.0","http":false,"raw":true},"b":{"subnet":"10.97.2.0","http":true,"raw":true},"c":{"subnet":"10.97.3.0","http":true,"raw":true}}}' | python3 gen.py "$CONF"
for i in $(seq 40); do r=$(docker exec "$P-cla" curl -s -m 2 -o /dev/null -w '%{http_code}' -H 'Host: hub' "http://$NET.1.2/x"); [ "$r" = 403 ] && { echo "  a denied after $(echo "$(date +%s.%N) - $T0" | bc)s (code $r)"; break; }; sleep 0.1; done | tee -a "$LOG"
log "  b still allowed: $(docker exec "$P-clb" curl -s -m2 -o /dev/null -w '%{http_code}' -H 'Host: hub' http://$NET.2.2/x)"
head2 "did any unrelated connection drop? (b and c should have 0 closes)"
for x in b c; do log "  $x closes: $(docker logs "$P-cl$x" 2>&1 | grep -c '"ev": "close"')"; done
log "  a's own stream/ws/raw closes (a's http rule changed): $(docker logs "$P-cla" 2>&1 | grep '"ev": "close"' | python3 -c 'import sys,json; [print("   ",json.loads(l)["what"]) for l in sys.stdin]' | sort | uniq -c | tr '\n' ' ')"
head2 "a wrong file leaves the old rules in force"
echo '{"cables":{"a":{"subnet":"10.97.1.0","http":true,"raw":true},"b":{"subnet":"10.97.2.0","http":true,"raw":true},"c":{"subnet":"10.97.3.0","http":true,"raw":true}},"bad":"listeners"}' | python3 gen.py "$CONF"
sleep 3
log "  after a broken listeners.json: b allowed? $(docker exec "$P-clb" curl -s -m2 -o /dev/null -w '%{http_code}' -H 'Host: hub' http://$NET.2.2/x) (old rules, expect 200); Envoy log: $(docker logs "$P-envoy" 2>&1 | grep -ci 'update failure') update failures"
log "  memory: $(docker stats --no-stream --format '{{.MemUsage}}' "$P-envoy")"
