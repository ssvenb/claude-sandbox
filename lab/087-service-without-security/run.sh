#!/bin/bash
# 087: a service without any security code: the gateway names the caller and decides each op.
N=87; . "$(dirname "$0")/../agentgateway/stand.sh"; . "$STAND/own.sh"; head1 "087 a service without security code"
ownall <<X
service 8 -- python3 -u /x/service.py
driver 1 -- sleep infinity
exec-a 2 -- sleep infinity
agent-a 3 -- sleep infinity
exec-b 4 -- sleep infinity
exec-c 5 -- sleep infinity
X
ALIASES="--alias sandbox" gateway "${NETS[@]}"
table() { printf '%-9s' caller; printf '%16s' /open_run /list /events /runs/a/{jobs,token,tunnel} /runs/b/{jobs,token,tunnel}; echo
  for c in driver exec-a agent-a exec-b exec-c; do { printf '%-9s' $c; docker exec "$P-$c" bash -c 'for p in /open_run /list /events /runs/{a,b}/{jobs,token,tunnel}; do case $p in *tunnel) o="-H Connection:Upgrade -H Upgrade:tunnel";; *events|*jobs) o=;; *) o="-d x";; esac; printf "%16s" $(curl -s -m 1 -o /dev/null -w "%{http_code}" $o http://sandbox$p); done'; echo; } > "$WORK/t-$c" & done; wait $(jobs -p | tail -5); cat "$WORK"/t-{driver,exec-a,agent-a,exec-b,exec-c}; }
head2 "who gets which op (200 and 101: carried out; 403: refused at the gateway). exec-c is a container the table does not name"; table
head2 "what reached the service, by what the gateway told it of the caller"; docker logs "$P-service" 2>&1 | awk '$2=="op"{print $5,$6,$4}' | sort | uniq -c
head2 "run b's executor tries to be somebody else"; L=$(docker logs "$P-service" 2>&1 | wc -l); in_ exec-b python3 /x/client.py forge
log "of these requests the service saw $(docker logs "$P-service" 2>&1 | tail -n +$(( L + 1 )) | grep -c ' op '), as anybody but executor@b: $(docker logs "$P-service" 2>&1 | tail -n +$(( L + 1 )) | grep ' op ' | grep -vc "\['executor@b'\]")"
head2 "the same table without the rules: does the gateway still drop what the client wrote?"
config <(sed '/^    authorization:/,/^      - require/d; s/^  policies:$/  policies: {}/' "$HERE/config.yaml"); sleep 1
for c in exec-b exec-c; do log "$c, x-caller: driver → $(in_ $c curl -s -m 2 -d x -H 'x-caller: driver' http://sandbox/list)"; done; config "$HERE/config.yaml"; sleep 1
head2 "a stream through the gateway, and who learns of its end"
in_ driver python3 /x/client.py stream /events 5; sleep 1.5; docker logs "$P-service" 2>&1 | tail -1 | sed 's/^/  the service: /'
docker exec -d "$P-exec-a" python3 /x/client.py stream /runs/a/jobs 60; sleep 2; docker kill "$P-exec-a" >/dev/null; log "  exec-a's container killed at $(date +%s.%3N)"; sleep 1.5; docker logs "$P-service" 2>&1 | tail -1 | sed 's/^/  the service: /'; docker start "$P-exec-a" >/dev/null
head2 "a tunnel through the gateway"; in_ agent-a python3 /x/client.py tunnel /runs/a/tunnel
head2 "the service's own address, round the gateway: TCP, from each caller (.8.10: the service; .8.2: the gateway there)"
for c in driver exec-a agent-a exec-b; do log "$c: $(docker exec "$P-$c" bash -c "for a in $NET.8.10:8000 $NET.8.2:80 $NET.1.10:80; do nc -z -w 1 \${a/:/ } 2>/dev/null && echo -n \"\$a OPEN; \" || echo -n \"\$a no; \"; done")"; done
head2 "a new run c: one line of data, while a stream is open"
docker exec "$P-driver" python3 /x/client.py stream /events 4 > "$WORK/s" & S=$!; sleep 1; T=$(now)
config <(sed "s/^.*@NET@.4.10.*$/&\n              \"@NET@.5.10\": {\"kind\": \"executor\", \"run\": \"c\"},/" "$HERE/config.yaml")
in_ exec-c bash -c 'until curl -sf -m 1 -d x http://sandbox/runs/c/token; do sleep .02; done'; log "  exec-c acts for run c $(( $(now) - T )) ms after the file changed; for run a: $(in_ exec-c curl -s -m 1 -o /dev/null -w '%{http_code}' -d x http://sandbox/runs/a/token)"; wait $S; log "  the driver's stream meanwhile: $(cat "$WORK/s")"
head2 "how long an op takes: 200 in a row on one connection, ms each"
t() { in_ "$1" python3 -c "
import http.client,time
c=http.client.HTTPConnection('$2',$3); c.connect(); t=[]
for _ in range(200): a=time.time(); c.request('GET','/runs/a/token'); c.getresponse().read(); t.append(time.time()-a)
t.sort(); print(f'{1000*t[100]:.2f} median, {1000*t[190]:.2f} at 95 %')"; }
log "  through the gateway: $(t exec-a sandbox 80); the service itself, from its own container: $(t service 127.0.0.1 8000)"
