#!/bin/bash
# 087, its slow part: does the gateway end a stream or a tunnel on which nobody says anything for MINUTES (default 20)? Beside run.sh, on names and subnets of its own.
M=${1:-20}; N=187; HERE=$(cd "$(dirname "$0")" && pwd); LOG=$HERE/results/quiet.log; . "$HERE/../agentgateway/stand.sh"; . "$STAND/own.sh"; head1 "087 silence, $M minutes"
ownall <<X
service 8 -- python3 -u /x/service.py
driver 1 -- sleep infinity
agent-a 3 -- sleep infinity
X
ALIASES="--alias sandbox" gateway "${NETS[@]}"
in_ driver python3 -c "
import http.client,time
c=http.client.HTTPConnection('sandbox',80); t=time.time(); c.request('GET','/events?quiet=$(( M * 60 ))'); r=c.getresponse(); print('  stream: first', r.read(5), end=' ')
try: print('then', r.read(4), f'after {time.time()-t:.0f} s')
except Exception as e: print('ENDED', type(e).__name__, f'after {time.time()-t:.0f} s')" > "$WORK/1" &
in_ agent-a python3 -c "
import socket,time
s=socket.create_connection(('sandbox',80)); s.sendall(b'GET /runs/a/tunnel HTTP/1.1\r\nHost: sandbox\r\nConnection: Upgrade\r\nUpgrade: tunnel\r\n\r\n'); s.recv(4096); t=time.time(); time.sleep($(( M * 60 )))
try: s.sendall(b'still there'); print('  tunnel: back', s.recv(99), f'after {time.time()-t:.0f} s')
except OSError as e: print('  tunnel: ENDED', e)" > "$WORK/2" &
wait $(jobs -p | tail -2); cat "$WORK/1" "$WORK/2"
