#!/bin/bash
# 080 (ASM-111's test with agentgateway): one service, each session its own path; then the same tricks without `normalize`.
N=80; . "$(dirname "$0")/../agentgateway/stand.sh"; head1 "080 a path for each session"
ca; net a 1; net b 2; net svc 8; service broker svc 8000; gateway a:1 b:2 svc:8; session a 1; session b 2
cat > "$WORK/pub/raw.py" <<'P'
import socket, sys   # raw.py: each argument a request target (or METHOD target|Host), all on ONE connection; prints each status and what the service saw
s = socket.create_connection(("gateway", 3000), 4); s.settimeout(4); f = s.makefile("rb")
for a in sys.argv[1:]:
    t, _, h = a.partition("|"); s.sendall(f"GET {t} HTTP/1.1\r\nHost: {h or 'gateway:3000'}\r\n\r\n".encode())
    st = f.readline().decode().split(" ", 2)
    if len(st) < 2: print(a, "-> connection closed"); break
    n = 0
    while (l := f.readline().strip().lower()): n = int(l.split(b":")[1]) if l.startswith(b"content-length") else n
    b = f.read(n).decode(); print(f"{a} -> {st[1]}", b[b.find('"path"'):b.find('"host"') - 2] if '"path"' in b else b.strip()[:60])
P
chmod 644 "$WORK/pub/raw.py"; r() { in_ "$1" python3 /ca/raw.py "${@:2}" 2>&1 | tail -3; }
tricks() { for t in /sessions/b/x /sessions/a/../b/x /sessions/a/%2e%2e/b/x /sessions/a/.%2E/b/x //sessions/b/x /sessions//b/x /sessions/a//../b/x /sessions/a/..%2Fb/x /sessions/a%2F..%2Fb/x "/sessions/a/..;x/b/x" "/sessions/a;x/../b/x" "/sessions/b;x/x" '/sessions/a/..\b/x' /sessions/%62/x /sessions/a/%252e%252e/b/x http://broker:8000/sessions/b/x http://gateway:3000/sessions/a/../b/x "/sessions/b/x|broker:8000" "/sessions/a/x?/../../b/x" /sessions/A/x /sessions/ab/x /; do r a "$t"; done; }
head2 "own paths"; r a /sessions/a/x; r b /sessions/b/x; r b /sessions/a/x
head2 "a for b's path"; tricks
head2 "two requests on one connection"; r a /sessions/a/1 /sessions/b/2; r a /sessions/a/1 /sessions/a/3
head2 "smuggling: a length and chunks in one request, with b's path in the body"
in_ a bash -c 'B=$(printf "0\r\n\r\nGET /sessions/b/smuggled HTTP/1.1\r\nHost: x\r\n\r\n"); printf "POST /sessions/a/x HTTP/1.1\r\nHost: x\r\nContent-Length: ${#B}\r\nTransfer-Encoding: chunked\r\n\r\n$B" | nc -w 2 gateway 3000 | grep -aE "^HTTP|path"'
head2 "what the service saw of a's requests for b (none is right; the service's log, $(docker logs "$P-broker" 2>&1 | wc -l) lines)"; docker logs "$P-broker" 2>&1 | awk '{print $3}' | sort | uniq -c
log "of them, as a server that resolves the path would read them, outside /sessions/a: $(docker logs "$P-broker" 2>&1 | awk '{print $3}' | python3 -c "
import sys, posixpath, urllib.parse
print([l for l in map(str.strip, sys.stdin) if not posixpath.normpath(urllib.parse.unquote(urllib.parse.unquote(l.split('?')[0]))).startswith(('/sessions/a', '/sessions/b/x')) ] )") (b's own one request is /sessions/b/x)"
head2 "without normalize: what then gets through"; config <(grep -v normalize "$HERE/config.yaml" | grep -v '^frontendPolicies'); sleep 1.5; tricks | grep -- '-> 200'
