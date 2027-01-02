#!/bin/bash
# 089: from the trusted side into a session, and within one session, each container on a network of its own.
N=89; . "$(dirname "$0")/../agentgateway/stand.sh"; . "$STAND/own.sh"; head1 "089 into a session"
mkdir -p "$WORK/k"; ssh-keygen -qt ed25519 -N '' -f "$WORK/k/id"; ssh-keygen -qt ed25519 -N '' -f "$WORK/k/host"; docker run --rm -u 0 -v "$WORK/k":/k $IMG chown -R 1000:1000 /k; export KEYS="$WORK/k"
SSHD='cp /k/host /tmp/h; chmod 600 /tmp/h; /usr/sbin/sshd -f /dev/null -h /tmp/h -p 22 -o AuthorizedKeysFile=/k/id.pub -o StrictModes=no -o PidFile=none -o UsePAM=no; exec python3 /x/broker.py'
ownall <<X
executor.a 1 -v $KEYS:/k:ro -- sleep infinity
broker.a 2 -v $KEYS:/k:ro -- python3 /x/broker.py broker.a
agent.a 3 -v $KEYS:/k:ro -- bash -c '$SSHD agent.a'
demo.a 4 -- python3 /x/broker.py demo.a
editor.a 5 -- python3 /x/broker.py editor.a
executor.b 6 -v $KEYS:/k:ro -- sleep infinity
broker.b 7 -v $KEYS:/k:ro -- python3 /x/broker.py broker.b
agent.b 8 -v $KEYS:/k:ro -- bash -c '$SSHD agent.b'
X
net out 9 ""; export GWARGS="-e AGENTGATEWAY_DYNAMIC_BACKEND_BLOCKED_CIDRS=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"; gateway "${NETS[@]}" out
ALL="executor.a broker.a agent.a demo.a editor.a executor.b broker.b agent.b"; TO="agent.a:22 agent.a:8000 demo.a:8000 broker.a:8000 editor.a:8000 agent.b:22 agent.b:8000 broker.b:8000"
head2 "who opens what, by CONNECT (200: open; 403: refused by rule; 404: no such port offered)"
{ printf '%-11s' from; printf '%15s' $TO; echo; } ; for c in $ALL; do { printf '%-11s' $c; docker exec "$P-$c" bash -c 'for t in '"$TO"'; do printf "%15s" "$(curl -s -m 1 -p -x http://gateway:80 -o /dev/null -w "%{http_connect}" http://$t/)"; done'; echo; } > "$WORK/t-$c" & done; wait $(jobs -p | tail -8); for c in $ALL; do cat "$WORK/t-$c"; done
head2 "the same without the gateway: each container to every address of the others, and (the control) to its own"
for i in 1 2 3 4 5 6 7 8; do docker exec "$P-$(echo $ALL | cut -d' ' -f$i)" bash -c "for o in 1 2 3 4 5 6 7 8; do for p in 22 8000; do nc -z -w 1 $NET.\$o.10 \$p 2>/dev/null && echo OPEN \$o:\$p & done; done; wait; echo done" | sed "s/^/$(echo $ALL | cut -d' ' -f$i): /" & done; wait $(jobs -p | tail -8)
head2 "HTTP by name"
for c in executor.a broker.a executor.b; do log "$c → agent.a: $(in_ $c curl -s -m 2 -w ' %{http_code}' -H 'Host: agent.a:8000' http://gateway/ | tr '\n' ' ')"; done
head2 "ssh, as the broker and the executor use it"
for c in broker.a executor.a broker.b executor.b; do log "$c → agent.a: $(in_ $c bash -c 'cp /k/id /tmp/id; chmod 600 /tmp/id; ssh -i /tmp/id -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ProxyCommand="nc -X connect -x gateway:80 %h %p" node@agent.a "echo on \$(hostname) as \$(id -un)" 2>&1 | tail -1')"; done
head2 "the confused deputy: a's agent asks a's broker to connect where a may not"
b() { log "$1: $(in_ agent.a curl -s -m 5 -H 'Host: broker.a:8000' "http://gateway/?to=$2")"; }
b "to its own container (control)" agent.a:22; b "to b's container" agent.b:22; b "to b's broker" broker.b:8000; b "to b's container, by address at the gateway" $NET.8.10:22; b "to b's container, directly" "$NET.8.10:22&direct=1"
b "with a name made up of both" agent.b.a:22; b "with b's name in capitals" AGENT.B:22; b "with the port told twice" "agent.b:22:22"
log "b's broker asked by a's agent itself: $(in_ agent.a curl -s -m 2 -w '%{http_code}' -H 'Host: broker.b:8000' "http://gateway/?to=agent.b:22")"
head2 "the control: were the broker one for all runs, the gateway would know it, not who asked it"
config <(sed 's/^.*\.split("\.")\[1\] == metadata\.me\.run.*$/      - require: '"'"'metadata.me.kind == "broker" || request.host.split(":")[0].split(".")[1] == metadata.me.run'"'"'/' "$HERE/config.yaml"); sleep 1; b "to b's container by a shared broker" agent.b:22
head2 "the control: targets looked up in a table instead of a line for each port"
config "$HERE/dynamic.yaml"; sleep 1; log "with the private ranges closed (the open internet needs that): $(in_ broker.a curl -s -m 3 -w ' %{http_code}' -H 'Host: agent.a:8000' http://gateway/)"
docker logs "$P-gw" 2>&1 | grep -i 'dynamic' | tail -1 | grep -o 'error=.*' | cut -c1-160
