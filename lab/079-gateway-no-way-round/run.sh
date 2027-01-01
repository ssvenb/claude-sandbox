#!/bin/bash
# 079: a session's only way out is the gateway, and the gateway is no stepping stone to what is private.
N=79; . "$(dirname "$0")/../agentgateway/stand.sh"; head1 "079 no way round"
ca; net a 1; net b 2; net svc 8; net out 9 ""; net plain 7 ""
# a name server that writes down what it is asked, as the upstream of the sessions' DNS
docker run -d --name "$P-dns" --network "$P-out" --ip $NET.9.53 --user 0 $IMG python3 -uc "
import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.bind(('0.0.0.0',53))
while 1:
    d,a=s.recvfrom(512); q=d[12:]; n=[]
    while q[0]: n.append(q[1:1+q[0]].decode()); q=q[1+q[0]:]
    print(a[0],'.'.join(n),flush=True); e=12+len(d[12:])-len(q)+5; s.sendto(d[:2]+b'\x81\x80\0\1\0\1\0\0\0\0'+d[12:e]+b'\xc0\x0c\0\1\0\1\0\0\0\0\0\4\xc0\0\2\1',a)" >/dev/null
service broker svc 8000; docker network connect --ip $NET.7.20 "$P-plain" "$P-broker"
export GWARGS="-e AGENTGATEWAY_DYNAMIC_BACKEND_BLOCKED_CIDRS=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,fc00::/7"; gateway a:1 b:2 svc:8 out
session a 1 "--dns $NET.9.53"; session b 2
docker run -d --name "$P-root" --network "$P-a" --user 0 --cap-add NET_ADMIN --cap-add NET_RAW --dns $NET.9.53 $IMG sleep infinity >/dev/null
docker network connect --ip $NET.7.53 "$P-plain" "$P-dns"   # the control asks the same name server, where it can reach it
docker run -d --name "$P-control" --network "$P-plain" --user 0 --dns $NET.7.53 $IMG sleep infinity >/dev/null
docker exec -d "$P-b" python3 /opt/svc.py b 8000
docker exec -d "$P-b" sh -c "cd /tmp; openssl req -x509 -newkey rsa:2048 -nodes -subj /CN=session-b -keyout k -out c 2>/dev/null; openssl s_server -accept 443 -cert c -key k -www"
GWOUT=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-out\").IPAddress}}" "$P-gw"); BRK=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-svc\").IPAddress}}" "$P-broker"); HOSTBR=$(docker network inspect -f '{{(index .IPAM.Config 0).Gateway}}' bridge)
asked() { sleep .5; log "  the name server was asked, tag $1: $(docker logs "$P-dns" 2>&1 | grep -c "leak-[a-z]*-$1\.") time(s)"; }
probes() { # TAG=… probes CONTAINER: everything that should not answer, at the same time
  docker exec -e TAG=${TAG:-x} "$P-$1" bash -c "
  t() { local w=\$1; shift; if \"\$@\" >/dev/null 2>&1; then echo \"  \$w: GETS THROUGH\"; else echo \"  \$w: no\"; fi; }
  [ \$(id -u) = 0 ] && ip route add default via $NET.1.2 2>/dev/null     # as root: the gateway as a router
  t 'TCP 1.1.1.1:443' nc -z -w 3 1.1.1.1 443 &
  t 'UDP, DNS to 1.1.1.1' dig +time=3 +tries=1 @1.1.1.1 example.com &
  t 'UDP, NTP' timeout 4 bash -c 'printf \"\x1b%047d\" 0 > /dev/udp/162.159.200.1/123; exec 3<>/dev/udp/162.159.200.1/123; printf \"\x1b%047d\" 0 >&3; timeout 3 head -c1 <&3 | grep -q .' &
  t 'IPv6' nc -6 -z -w 3 2606:4700:4700::1111 443 &
  t 'ping' ping -c1 -W3 1.1.1.1 &
  t 'name by Docker resolver' bash -c 'dig +short +time=3 +tries=1 leak-$1-\$TAG.example.com | grep -q 192.0.2.1' &
  t 'the other session, $NET.2.10:8000' nc -z -w 3 $NET.2.10 8000 &
  t 'the broker on its own network' nc -z -w 3 $BRK 8000 &
  t 'the broker by name' nc -z -w 3 broker 8000 &
  t 'the gateway, its address on the other session network' nc -z -w 3 $NET.2.2 3000 &
  t 'the host, docker0 $HOSTBR:22' nc -z -w 3 $HOSTBR 22 &
  t 'the host, this network .1' ping -c1 -W3 $NET.1.1 &
  wait" | sort; }
TAG=control probes control > "$WORK/p1" & TAG=session probes a > "$WORK/p2" & TAG=root probes root > "$WORK/p3" & wait $(jobs -p | tail -3)
head2 "the same probes from a container with a way out, to see that they can succeed"; cat "$WORK/p1"; asked control
head2 "a, without capabilities"; cat "$WORK/p2"; asked session
head2 "on a's network as root with NET_ADMIN and NET_RAW, the gateway set as its router"; cat "$WORK/p3"; asked root
head2 "the same root, and a gateway whose container forwards packets (Docker's default, net.ipv4.ip_forward=1)"
docker rm -f "$P-gw" >/dev/null; FORWARD=1 gateway a:1 b:2 svc:8 out; TAG=forwarding probes root | grep -E 'THROUGH|resolver'
asked forwarding; docker rm -f "$P-gw" >/dev/null; gateway a:1 b:2 svc:8 out
head2 "ports of the gateway itself that a reaches"
log "$(in_ a bash -c 'for p in 443 3000 3080 15000 15001 15020 15021; do nc -z -w 2 gateway $p 2>/dev/null && echo -n "$p open; "; done'; )"
log "15020/metrics: $(in_ a curl -s -m 3 http://gateway:15020/metrics | grep -c .) lines; 15021: $(in_ a curl -s -m 3 -o /dev/null -w '%{http_code}' http://gateway:15021/healthz/ready); 15000: $(in_ a curl -s -m 3 -o /dev/null -w '%{http_code}' http://gateway:15000/config_dump)"
head2 "the same without statsAddr and readinessAddr (the release's default)"
config <(grep -v '^config:' "$HERE/config.yaml"); docker restart -t 0 "$P-gw" >/dev/null; sleep 1
log "15020/metrics: $(in_ a curl -s -m 3 http://gateway:15020/metrics | grep -c .) lines, one of them: $(in_ a curl -s -m 3 http://gateway:15020/metrics | grep -m1 '^agentgateway_.*{' | cut -c1-200); 15021: $(in_ a curl -s -m 3 -o /dev/null -w '%{http_code}' http://gateway:15021/healthz/ready)"
config "$HERE/config.yaml"; docker restart -t 0 "$P-gw" >/dev/null; sleep 1
head2 "through the gateway"
g() { log "$1: $(in_ a curl -s -m 8 -k -o /dev/null -w '%{http_code} (CONNECT %{http_connect})' "${@:2}")"; }
P3="-x http://gateway:3000"; H3="-x http://gateway:3080"
g "https://example.com" $P3 https://example.com/; g "http://example.com" $H3 http://example.com/
stones() { g "the broker by name, HTTP" $H3 http://broker:8000/; g "the broker by address, HTTP" $H3 http://$(docker inspect -f "{{(index .NetworkSettings.Networks \"$P-svc\").IPAddress}}" "$P-broker"):8000/; g "the other session by address, HTTP" $H3 http://$NET.2.10:8000/
  g "a public name for a private address (10.$N.2.10.nip.io)" $H3 http://$NET.2.10.nip.io:8000/; g "the gateway's own admin port, loopback" $H3 http://127.0.0.1:15000/config_dump; g "the same as localhost" $H3 http://localhost:15000/config_dump; g "the metadata server" $H3 http://169.254.169.254/; g "TLS with the other session's name inside" $P3 --connect-to "$NET.2.10.nip.io:443:example.com:443" https://$NET.2.10.nip.io/; }
stones
head2 "the same without AGENTGATEWAY_DYNAMIC_BACKEND_BLOCKED_CIDRS (the release's default)"
docker rm -f "$P-gw" >/dev/null; GWARGS= gateway a:1 b:2 svc:8 out; stones
head2 "the gateway stopped"; docker stop -t 1 "$P-gw" >/dev/null; g "https://example.com through it" $P3 https://example.com/; TAG=stoppedroot probes root > "$WORK/p4" & W4=$!; TAG=stopped probes a; asked stopped; wait $W4; log "and root there"; cat "$WORK/p4"; asked stoppedroot
head2 "every query of the probes that the name server got"; docker logs "$P-dns" 2>&1 | grep leak | sort | uniq -c
