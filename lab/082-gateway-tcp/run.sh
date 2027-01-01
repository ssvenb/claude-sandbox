#!/bin/bash
# 082: ssh and psql to a host behind each of two stand-in VPN containers, both hosts at 10.50.0.10. a may, b may not.
N=82; . "$(dirname "$0")/../agentgateway/stand.sh"; head1 "082 plain TCP"; PG=postgres:18-alpine
ca; docker run --rm $IMG sh -c 'ssh-keygen -q -t ed25519 -N "" -f /tmp/i; cat /tmp/i; echo ===; cat /tmp/i.pub' > "$WORK/k"; sed "/^===/,\$d" "$WORK/k" > "$WORK/pub/id"; sed "1,/^===/d" "$WORK/k" > "$WORK/pub/id.pub"; cp "$HERE/proxy.py" "$WORK/pub/"
net a 1; net b 2; net cfg 8; docker run --rm $PG postgres --version
for v in vpn-a vpn-b; do # the VPN container: the proxy on the config level's network, and "inside" the private host: an address on its loopback, with sshd and PostgreSQL
  docker run -d --name "$P-$v" --hostname "inside-$v" --network "$P-cfg" --network-alias $v --user 0 --cap-add NET_ADMIN -v "$WORK/pub":/ca:ro $IMG sh -c 'ip addr add 10.50.0.10/32 dev lo; ssh-keygen -A >/dev/null; useradd -m u; mkdir -p /home/u/.ssh; cp /ca/id.pub /home/u/.ssh/authorized_keys; chown -R u /home/u/.ssh; /usr/sbin/sshd -o ListenAddress=10.50.0.10; exec python3 -u /ca/proxy.py' >/dev/null
  docker run -d --name "$P-pg-$v" --network "container:$P-$v" -e POSTGRES_PASSWORD=pw -e POSTGRES_DB=db_of_${v/-/_} $PG -c listen_addresses=10.50.0.10 >/dev/null; done
gateway a:1 b:2 cfg:8; session a 1; session b 2
for v in vpn-a vpn-b; do for _ in $(seq 60); do docker exec "$P-pg-$v" pg_isready -q -h 10.50.0.10 && break; sleep .3; done; done
sshx() { in_ $1 sh -c "cp /ca/id /tmp/id; chmod 600 /tmp/id; timeout 10 ssh -i /tmp/id -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o 'ProxyCommand=nc -X connect -x gateway:3001 %h %p' u@$2 hostname 2>&1" | tail -1; }
psqlx() { in_ $1 sh -c "socat TCP-LISTEN:$3,fork,reuseaddr,bind=127.0.0.1 PROXY:gateway:$2:5432,proxyport=3001 2>/dev/null & sleep .3; PGPASSWORD=pw PGCONNECT_TIMEOUT=5 psql -h 127.0.0.1 -p $3 -U postgres -d $4 -Atc 'select current_database()' 2>&1" | head -1 | cut -c1-150; }
for s in a b; do head2 "session $s"; for v in vpn-a vpn-b; do log "ssh host.$v: $(sshx $s host.$v)"; log "psql host.$v, by socat in the session: $(psqlx $s host.$v $([ $v = vpn-a ] && echo 15433 || echo 15434) db_of_${v/-/_} 2>&1 )"; done
  log "psql gateway:15432 (vpn-a), no helper: $(in_ $s sh -c "PGPASSWORD=pw PGCONNECT_TIMEOUT=5 psql -h gateway -p 15432 -U postgres -d db_of_vpn_a -Atc 'select current_database()' 2>&1" | head -1 | cut -c1-150)"
  log "CONNECT: host.vpn-a:80 $(in_ $s curl -s -m 4 -p -x http://gateway:3001 -o /dev/null -w '%{http_connect}' http://host.vpn-a:80/), 10.50.0.10:22 $(in_ $s curl -s -m 4 -p -x http://gateway:3001 -o /dev/null -w '%{http_connect}' http://10.50.0.10:22/), host.vpn-a:22 with Host: host.vpn-b $(in_ $s sh -c "printf 'CONNECT host.vpn-a:80 HTTP/1.1\r\nHost: host.vpn-b:22\r\n\r\n' | nc -w 3 gateway 3001 | head -1" | tr -d '\r')"; done
head2 "what each VPN container was asked for"; for v in vpn-a vpn-b; do log "$v: $(docker logs "$P-$v" 2>&1 | sort | uniq -c | tr '\n' ';')"; done
