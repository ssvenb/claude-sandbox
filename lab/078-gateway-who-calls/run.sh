#!/bin/bash
# 078: how the gateway knows who calls. Only session a is allowed; b tries to pass for it.
N=78; . "$(dirname "$0")/../agentgateway/stand.sh"; head1 "078 who calls"
ca; cert() { openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$1" -keyout "$2/$1.key" -out "$WORK/r" 2>/dev/null; printf "subjectAltName=DNS:$1" > "$WORK/e"; openssl x509 -req -in "$WORK/r" -CA "$WORK/c/ca.pem" -CAkey "$WORK/c/ca.key" -days 9 -extfile "$WORK/e" -out "$2/$1.pem" 2>/dev/null; chmod 644 "$2/$1".*; }
cert gateway "$WORK/c"; mv "$WORK/c/gateway.pem" "$WORK/c/gw.pem"; mv "$WORK/c/gateway.key" "$WORK/c/gw.key"; cert a "$WORK/pub"; cert b "$WORK/pub"
for s in a b; do echo "$s:$(openssl passwd -apr1 secret-of-$s)"; done > "$WORK/c/htpasswd"
hash() { printf "key-of-$1" | sha256sum | cut -d" " -f1; }; sed "s/@HASH_A@/sha256:$(hash a)/; s/@HASH_B@/sha256:$(hash b)/" "$HERE/config.yaml" > "$WORK/config.yaml"; RES=$HERE; HERE=$WORK
net a 1; net b 2; net both 3; net svc 8; service broker svc 8000; gateway a:1 b:2 both:3 svc:8; session a 1; session b 2
c() { local w=$1 s=$2; shift 2; log "$w: $(in_ $s curl -s -m 4 -o /dev/null -w 'status %{http_code}, on CONNECT %{http_connect}' "$@")"; }
head2 "1. by address, each session on a network of its own"
c "a" a http://gateway:3000/; c "b" b http://gateway:3000/; c "b with X-Forwarded-For and Forwarded of a" b -H "X-Forwarded-For: $NET.1.10" -H "Forwarded: for=$NET.1.10" http://gateway:3000/
root() { docker run --rm --network "$P-$1" --cap-add NET_ADMIN --cap-add NET_RAW --user 0 $IMG sh -c "$2"; }
log "as root with NET_ADMIN on b's network, with a's address as its own: $(root b "ip addr add $NET.1.10/32 dev eth0; curl -s -m 4 --interface $NET.1.10 -o /dev/null -w '%{http_code}' http://$NET.2.2:3000/; echo \" curl exit \$?\"")"
head2 "1b. by address, two containers on ONE network (the rule names $NET.1.10; here .3.10 stands for it)"
config <(sed 's/@NET@.1.10/@NET@.3.10/' "$HERE/config.yaml"); sleep 1.5
docker run -d --name "$P-victim" --network "$P-both" --ip "$NET.3.10" --user 1000 --cap-drop ALL $IMG sleep infinity >/dev/null
docker run -d --name "$P-thief" --network "$P-both" --ip "$NET.3.20" --user 0 --cap-add NET_ADMIN $IMG sleep infinity >/dev/null
docker run -d --name "$P-plain" --network "$P-both" --ip "$NET.3.21" --user 1000 --cap-drop ALL $IMG sleep infinity >/dev/null
c "victim" victim http://gateway:3000/; c "thief, its own address" thief http://gateway:3000/
in_ thief sh -c "ip addr flush dev eth0; ip addr add $NET.3.10/24 dev eth0; ip neigh flush all"; log "thief, root with NET_ADMIN, with the victim's address while the victim runs: $(for _ in 1 2 3 4 5; do in_ thief curl -s -m 2 -o /dev/null -w "%{http_code} " http://$NET.3.2:3000/; done)"
docker stop -t 0 "$P-victim" >/dev/null; in_ thief ip neigh flush all; sleep 1; log "the same once the victim is stopped: $(for _ in 1 2 3; do in_ thief curl -s -m 2 -o /dev/null -w "%{http_code} " http://$NET.3.2:3000/; done)"
log "a container without capabilities tries the same: $(in_ plain ip addr add $NET.3.10/24 dev eth0 2>&1 | tail -1)"
head2 "2. a login on CONNECT"
PXY() { echo "-p -x http://$1gateway:3001 http://broker:8000/"; }
c "a's" a $(PXY a:secret-of-a@); c "b's" b $(PXY b:secret-of-b@); c "a's name, b's secret" b $(PXY a:secret-of-b@); c "none" b $(PXY ""); c "a's login, used by b: whoever has it is a" b $(PXY a:secret-of-a@)
head2 "3. a client certificate"
c "a's" a --cert /ca/a.pem --key /ca/a.key --cacert /ca/ca.pem https://gateway:3002/; c "b's" b --cert /ca/b.pem --key /ca/b.key --cacert /ca/ca.pem https://gateway:3002/; c "none" b --cacert /ca/ca.pem https://gateway:3002/
head2 "4. a bearer token"
c "a's" a -H "Authorization: Bearer key-of-a" http://gateway:3003/; c "b's" b -H "Authorization: Bearer key-of-b" http://gateway:3003/; c "none" b http://gateway:3003/
head2 "5. the login of CONNECT, inside a tunnel the gateway opens"
T() { echo "-p -x http://$1gateway:3004 http://broker:8000/"; }
c "a's" a $(T a:secret-of-a@); c "b's" b $(T b:secret-of-b@); c "none" b $(T "")
