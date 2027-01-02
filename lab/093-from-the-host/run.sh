#!/bin/bash
# 093: from the host's run.sh to a service without our key, by three ways, and another local user who tries the same.
N=93; . "$(dirname "$0")/../agentgateway/stand.sh"; . "$STAND/own.sh"; head1 "093 from the host"; ME=$(id -u); ca
mkdir -m 700 "$WORK/own"; openssl rand -hex 32 | tr -d '\n' > "$WORK/own/token"
crt() { openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$1" -keyout "$2.key" -out "$WORK/r" 2>/dev/null; echo "$4" > "$WORK/e"; openssl x509 -req -in "$WORK/r" -CA "$3.pem" -CAkey "$3.key" -days 2 -extfile "$WORK/e" -out "$2.pem" 2>/dev/null; }
cp "$WORK/c/ca.key" "$WORK/own/ca.key"; cp "$WORK/pub/ca.pem" "$WORK/own/ca.pem"; crt gateway "$WORK/c/gw" "$WORK/own/ca" "subjectAltName=IP:127.0.0.1"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 30 -subj "/CN=host callers" -addext "keyUsage=critical,keyCertSign" -keyout "$WORK/own/host-ca.key" -out "$WORK/own/host-ca.pem" 2>/dev/null; cp "$WORK/own/host-ca.pem" "$WORK/c/"; crt host "$WORK/own/host" "$WORK/own/host-ca" "extendedKeyUsage=clientAuth"; chmod 600 "$WORK"/own/*; chmod 644 "$WORK"/c/*
ownall <<X
relay 1 --user $ME:$(id -g) -v $WORK/own:/s -- sh -c 'until nc -z gateway 80; do sleep .1; done; exec socat UNIX-LISTEN:/s/services.sock,mode=600,fork,max-children=200 TCP:gateway:80'
service 8 -- python3 -u /x/service.py
X
net out 9 ""; cp "$HERE/config.yaml" "$WORK/config.in"; sed -i "s/@HASH@/sha256:$(sha256sum < "$WORK/own/token" | cut -d' ' -f1)/" "$WORK/config.in"
HERE_=$HERE; HERE=$WORK/in; mkdir "$HERE"; cp "$WORK/config.in" "$HERE/config.yaml"; export GWARGS="-p 127.0.0.1:18443:8443 -p 127.0.0.1:18444:8444 -p 127.0.0.1:18445:8445"; gateway "${NETS[@]}" out; HERE=$HERE_; sleep .5
# another local user: OTHER="sudo -u somebody" on a host where that can be; else a container in the host's own network with the host's files and another uid
other() { if [ -n "${OTHER:-}" ]; then $OTHER "$@"; else docker run --rm --network host --user 1234:1234 -v "$WORK":"$WORK" -v "$HERE":"$HERE":ro $IMG "$@"; fi; }
WAYS="socket cert token bare"
head2 "the user (uid $ME) by each way"; for w in $WAYS; do log "  $w: $(python3 "$HERE/host.py" $w "$WORK")"; done
head2 "another local user, with the same program"; for w in $WAYS; do other python3 "$HERE/host.py" $w "$WORK" > "$WORK/o-$w" 2>&1 & done; wait $(jobs -p | tail -4); for w in $WAYS; do log "  $w: $(tail -1 "$WORK/o-$w")"; done
log "  … without any credential, on the ports: cert $(other curl -s -m 3 -k -o /dev/null -w '%{http_code} (exit %{exitcode})' https://127.0.0.1:18443/list), token $(other curl -s -m 3 -k -o /dev/null -w '%{http_code}' https://127.0.0.1:18444/list), with a made-up token $(other curl -s -m 3 -k -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer x' https://127.0.0.1:18444/list), x-caller: host $(other curl -s -m 3 -k -o /dev/null -w '%{http_code}' -H 'x-caller: host' https://127.0.0.1:18444/list)"
OUT=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-out\").IPAddress}}" "$P-gw"); log "  … at the gateway's address on its way out, $OUT:80 (way 1's port, published nowhere): $(other curl -s -m 3 -w ' %{http_code}' -H 'x-caller: host' http://$OUT/list)"
log "  the files: $(other ls "$WORK/own" 2>&1 | tail -1)"
head2 "the gateway away, and another local user listening in its place"
docker stop -t 0 "$P-gw" >/dev/null
cat > "$WORK/pub/thief.py" <<'X'
import socket, ssl, subprocess, threading
subprocess.run("openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=gateway -addext subjectAltName=IP:127.0.0.1 -keyout /tmp/tk -out /tmp/tc", shell=True, capture_output=True); c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("/tmp/tc", "/tmp/tk")
def at(port, tls):
    s = socket.create_server(("127.0.0.1", port)); print(port, "taken", flush=True)
    while True:
        k = s.accept()[0]
        try: k = c.wrap_socket(k, server_side=True) if tls else k; d = k.recv(4096); print(port, "GOT", "the token" if b"Bearer" in d else d[:40], flush=True); k.close()
        except OSError as e: print(port, "got nothing:", type(e).__name__, flush=True)
for p, t in ((18443, 1), (18444, 1), (18445, 0)): threading.Thread(target=at, args=(p, t)).start()
X
chmod 644 "$WORK/pub/thief.py"; if [ -n "${OTHER:-}" ]; then $OTHER timeout 12 python3 "$WORK/pub/thief.py" > "$WORK/thief" 2>&1 & else docker run -d --name "$P-thief" --network host --user 1234:1234 -v "$WORK/pub":"$WORK/pub":ro $IMG python3 -u "$WORK/pub/thief.py" >/dev/null; fi; sleep 2.5
for w in $WAYS; do log "  the user, $w: $(python3 "$HERE/host.py" $w "$WORK")"; done; sleep .5; log "  the other user got: $(if [ -n "${OTHER:-}" ]; then cat "$WORK/thief"; else docker logs "$P-thief" 2>&1; fi | grep -v taken | sort | uniq -c | tr -s ' ' | tr '\n' ';')"; docker rm -f "$P-thief" >/dev/null 2>&1
head2 "can the gateway listen on a unix socket itself?"
for a in unix:/c/x.sock /c/x.sock; do printf 'gateways: {default: {port: 80, bindAddress: "%s"}}\nroutes: [{backends: [{host: "x:1"}]}]\n' $a > "$WORK/c/u.yaml"; chmod 644 "$WORK/c/u.yaml"; log "  bindAddress: $a → $(docker run --rm -v "$WORK/c":/c:ro $GWIMG -f /c/u.yaml --validate-only 2>&1 | tail -1 | cut -c1-160)"; done
log "what each way takes of ours in run.sh: socket: $(grep -c 'Unix' "$HERE/host.py") lines; a certificate: $(grep -c 'load_cert_chain\|create_default_context\|HTTPSConnection' "$HERE/host.py") lines and a CA with two certificates; a token: 1 line more than TLS"
