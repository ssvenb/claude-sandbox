#!/bin/bash
# 088: our own wire through the gateway as plain TCP: what the gateway can decide, and whether it can say who calls.
N=88; . "$(dirname "$0")/../agentgateway/stand.sh"; . "$STAND/own.sh"; head1 "088 our own wire through the gateway"
ownall <<X
service 8 -- python3 -u /x/service.py
driver 1 -- sleep infinity
exec-a 2 -- sleep infinity
agent-a 3 -- sleep infinity
X
ALIASES="--alias sandbox" gateway "${NETS[@]}"
ask() { log "$1, $3${4:+ with the key of $4}: $(in_ "$1" python3 /x/client.py "$2" "$3" ${4:-})"; }
saw() { sleep .2; docker logs "$P-service" 2>&1 | tail -n "$1" | sed 's/^/    the service: /'; }
head2 "as today: the handshake, passed on unread"
ask driver 17810 list driver; ask exec-a 17810 token executor@a; ask exec-a 17810 list executor@a; ask agent-a 17810 token container@a
log "… exec-a with the driver's key (stolen): the gateway cannot see it"; ask exec-a 17810 list driver; saw 4
head2 "without the key: what the service gets from the gateway"; ask driver 9000 list; ask exec-a 9000 token; saw 2
log "the gateway's reference names PROXY protocol $(wc -l < "$HERE/results/schema.txt") times, each for what it ACCEPTS from a client (results/schema.txt); no setting sends it to a backend"
head2 "the name as a port of the service's"; ask driver 9001 list; ask exec-a 9001 token; ask agent-a 9001 token
head2 "the name as a header of a CONNECT"; ask driver 9100 list; ask exec-a 9100 token; saw 2
log "the gateway's log: $(docker logs "$P-gw" 2>&1 | grep -iE 'warn|error' | tail -3)"
