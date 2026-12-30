#!/bin/bash
# 053a / ASM-75 as far as it goes without a real login: our real credential proxy (held by hold_proxy.py on a made-up login, a stand-in for
# Anthropic's API behind it), reached from an OpenShell sandbox as one allowed tcp endpoint. Writes results/run.log.
# PROXY=host:port and TOKENFILE: where hold_proxy.py's proxy is and its container token (README.md, "How to run").
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG=$HERE/results/run.log; : > "$LOG"
WORK=$(mktemp -d); . "$HERE/stand.sh"
trap 'stand_down; docker rm -f lab053-relay >/dev/null 2>&1; rm -rf "$WORK"' EXIT
stand_images; docker image inspect lab-claude-forwarder:1 >/dev/null 2>&1 || docker build -q -t lab-claude-forwarder:1 -f "$HERE/Dockerfile.claude" "$HERE" >/dev/null
log "openshell $OSV, driver from desktop v0.1.15, docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"
# published on this host, as our stack's service would be: a relay of bytes to where the proxy runs
docker run -d --name lab053-relay -p "$HOSTIP:17814:17814" $AGENT python3 -c '
import socket,sys,threading
h,p=sys.argv[1].split(":"); l=socket.create_server(("0.0.0.0",17814))
def pump(a,b):
    try:
        while d:=a.recv(65536): b.sendall(d)
        b.shutdown(1)
    except OSError: pass
while 1:
    c,_=l.accept(); u=socket.create_connection((h,int(p)))
    for x in ((c,u),(u,c)): threading.Thread(target=pump,args=x,daemon=True).start()' "$PROXY" >/dev/null
gw_config "$WORK/g.toml"; gw_start "$WORK/g.toml" || exit 1
"$OSH" sandbox create --name c --from lab-claude-forwarder:1 --policy "$HERE/policy.yaml" --env LANG=C.UTF-8 --no-tty --detach -- sleep infinity 2>&1 | grep -iE 'error|×' | tee -a "$LOG"
"$OSH" sandbox exec -n c --no-tty -- sh -c 'mkdir -p /sandbox/handed; umask 077; cat > /sandbox/handed/token' < "$TOKENFILE"
"$OSH" sandbox exec -n c --no-tty -- sh -c 'cat > /sandbox/s.sh' < "$HERE/in-sandbox.sh"
T=420 sb c sh /sandbox/s.sh host.openshell.internal:17814 | tee -a "$LOG"
log "one of Claude's hosts directly: $(sb c curl -sS -m 20 -o /dev/null -w '%{http_code}' https://api.anthropic.com/ | tail -1)"
log "curl to our proxy's port (the rule names python alone): $(sb c curl -sS -m 20 http://host.openshell.internal:17814/ | tail -1)"
log "== denials"; "$OSH" logs c --since 15m --source sandbox 2>/dev/null | grep -iE 'DENIED' | cut -c1-220 | tail -5 | tee -a "$LOG"
