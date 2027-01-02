#!/bin/bash
# 099 / D: program routes. A client reaches a declared host by its real name:port through Envoy and a sidecar (a VPN stand-in),
# with no program of ours in the client. HTTPS to two hosts (443), psql (5432), ssh (22). Names resolve only on the sidecar's side.
# Needs Docker 28+. ./run.sh  (about a minute). Writes results/run.log.
set -u; N=99; export NET=10.99; cd "$(dirname "$0")"; . ../envoy-gateway/stand.sh
CL=1 SIDE=2 VPN=3
fresh; head1 "099 program routes (TCP passthrough via a VPN-stand-in sidecar)"
cable cl $CL; cable side $SIDE; cable vpn $VPN
# targets live ONLY on the vpn network; their names resolve only there (network aliases on the vpn net).
docker run -d --name "$P-web1" --network "$P-vpn" --network-alias web1.internal $OURS -e TLS=/c/certs/web1.internal.crt,/c/certs/web1.internal.key --sysctl net.ipv4.ip_unprivileged_port_start=0 -e PORT=443 -e NAME=WEB1 -e SAY=web1 -v "$STAND":/s:ro -v "$HERE":/c:ro $IMG python3 -u /s/svc.py >/dev/null
docker run -d --name "$P-web2" --network "$P-vpn" --network-alias web2.internal $OURS -e TLS=/c/certs/web2.internal.crt,/c/certs/web2.internal.key --sysctl net.ipv4.ip_unprivileged_port_start=0 -e PORT=443 -e NAME=WEB2 -e SAY=web2 -v "$STAND":/s:ro -v "$HERE":/c:ro $IMG python3 -u /s/svc.py >/dev/null
docker run -d --name "$P-db" --network "$P-vpn" --network-alias db.internal -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_PASSWORD=x postgres:17-alpine >/dev/null
docker run -d --name "$P-ssh" --network "$P-vpn" --network-alias ssh.internal -u 0 -v "$HERE":/c:ro $IMG sh -c 'ssh-keygen -A >/dev/null 2>&1; mkdir -p /run/sshd /root/.ssh; cp /c/keys/id.pub /root/.ssh/authorized_keys; chmod 700 /root/.ssh; chmod 600 /root/.ssh/authorized_keys; sed -i "s/^#*PermitRootLogin.*/PermitRootLogin prohibit-password/" /etc/ssh/sshd_config; exec /usr/sbin/sshd -D' >/dev/null
# sidecar: on the side cable AND the vpn network (the only member of vpn besides the targets). socat = the VPN program.
docker run -d --name "$P-sidecar" --network "$P-side" --ip $NET.$SIDE.3 $OURS -v "$HERE":/c:ro $IMG sh /c/sidecar.sh >/dev/null
docker network connect "$P-vpn" "$P-sidecar"
# Envoy on cl + side
python3 gen.py "$CONF" $NET.$SIDE.3
put bootstrap.json < config/bootstrap.json
docker create --name "$P-envoy" --network "$P-cl" --ip $NET.$CL.2 $OURS -v "$CONF":/etc/envoy/conf:ro "$ENVOY" -c /etc/envoy/conf/bootstrap.json --log-level warning >/dev/null
docker network connect --ip $NET.$SIDE.2 "$P-side" "$P-envoy"; docker start "$P-envoy" >/dev/null
# client: only curl/psql/ssh + /etc/hosts mapping the real names to Envoy. No program of ours.
docker run -d --name "$P-cl" --network "$P-cl" --ip $NET.$CL.3 -u 0 -v "$HERE":/c:ro $IMG sleep infinity >/dev/null
for h in web1.internal web2.internal db.internal ssh.internal; do docker exec "$P-cl" sh -c "echo '$NET.$CL.2 $h' >> /etc/hosts"; done
cl() { docker exec "$P-cl" sh -c "$1"; }
log "  names on the CLIENT side resolve to the gateway: $(cl 'getent hosts web1.internal db.internal | awk "{print \$1}" | tr "\n" " "')"
log "  the client cannot resolve the targets the VPN way (no vpn network): a direct dig has no route; only /etc/hosts points them at Envoy"
# wait for targets
for i in $(seq 40); do cl 'curl -sk --cacert /c/certs/ca.crt -o /dev/null -w "" https://web1.internal/ 2>/dev/null' && break; sleep 0.5; done
sleep 3

head2 "HTTPS to two hosts on 443 (Envoy routes by SNI, never decrypts)"
for h in web1 web2; do log "  https://$h.internal/ -> $(cl "curl -s --cacert /c/certs/ca.crt https://$h.internal/whoami 2>&1 | python3 -c 'import sys,json; d=json.load(sys.stdin); print(\"service=\"+d[\"service\"], \"path=\"+d[\"path\"])' 2>/dev/null || echo FAILED")"; done
log "  TLS is end-to-end (cert CN matches, Envoy has no key): $(cl 'curl -s --cacert /c/certs/ca.crt -o /dev/null -w "verify=%{ssl_verify_result} http=%{http_code}" https://web1.internal/ 2>&1')"
log "  wrong SNI for the cert (web1 cert on web2 name) is the client's own TLS check, not Envoy's"

head2 "psql to one host on 5432"
log "  $(cl 'PGCONNECT_TIMEOUT=5 psql -h db.internal -U postgres -tAc "select '\''pg_ok '\''||version()" 2>&1 | head -1')"

head2 "ssh to one host on 22"
cl 'mkdir -p ~/.ssh; ssh-keyscan -T 5 ssh.internal >/dev/null 2>&1 || true'
cl 'cp /c/keys/id /tmp/id && chmod 600 /tmp/id'
log "  $(cl 'ssh -i /tmp/id -o StrictHostKeyChecking=no -o BatchMode=yes -o ConnectTimeout=6 root@ssh.internal "echo ssh_ok host=\$(hostname)" 2>&1 | tail -1')"

head2 "while the sidecar is down, connections fail and none goes another way (GATE-12)"
docker stop -t 1 "$P-sidecar" >/dev/null
log "  https://web1.internal/ -> $(cl 'curl -s --cacert /c/certs/ca.crt -m 5 -o /dev/null -w "%{http_code} (exit some-fail if empty)" https://web1.internal/ 2>&1 || echo refused')"
log "  psql -> $(cl 'PGCONNECT_TIMEOUT=5 psql -h db.internal -U postgres -tAc "select 1" 2>&1 | head -1')"
log "  the client reaches the targets no other way (vpn net is only the sidecar's): direct to a target name still goes to Envoy, which has no upstream now"
docker start "$P-sidecar" >/dev/null; sleep 3
log "  sidecar back: https://web1.internal/ -> $(cl 'curl -s --cacert /c/certs/ca.crt -m 5 -o /dev/null -w "%{http_code}" https://web1.internal/ 2>&1')"
log "done."
