#!/bin/bash
# 054 / ASM-82: the driver's https_proxy is a CONNECT proxy of ours with a login, alone on the "VPN" network; which sandbox reaches a
# host there is its policy's to say. First with the stock supervisor image, then with ours that names a DNS server. Writes results/run.log.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG=$HERE/results/run.log; : > "$LOG"
WORK=$(mktemp -d); . "$HERE/stand.sh"; T=40
down() { stand_down; docker rm -f lab054-proxy lab054-inside lab054-dns >/dev/null 2>&1; docker network rm lab054-vpn >/dev/null 2>&1; rm -rf "$WORK"; }
trap down EXIT
exec > >(tee -a "$LOG") 2>&1; log() { echo "$*"; }
stand_images; log "openshell $OSV, driver from desktop v0.1.15, docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"
mkdir "$WORK/x"; cp "$HERE"/*.py "$WORK/x/"; ( cd "$WORK/x"; openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=lab CA" -keyout ca.key -out ca.pem
 openssl req -newkey rsa:2048 -nodes -subj "/CN=app.vpn.lab" -keyout key.pem -out r.csr; printf 'subjectAltName=DNS:app.vpn.lab' > ext
 openssl x509 -req -in r.csr -CA ca.pem -CAkey ca.key -days 2 -extfile ext -out cert.pem ) 2>/dev/null
AUTH="gw:$(openssl rand -hex 12)"; mkdir "$WORK/gw"; cp "$WORK/x/ca.pem" "$WORK/gw/"; printf %s "$AUTH" > "$WORK/gw/auth"; chmod 600 "$WORK/gw/auth"; chmod 755 "$WORK" "$WORK/x"; chmod 644 "$WORK"/x/*
docker network create --internal --subnet 10.77.0.0/24 lab054-vpn >/dev/null
docker run -d --name lab054-inside --user 0 --network lab054-vpn --ip 10.77.0.10 -v "$WORK/x":/x:ro $AGENT python3 /x/inside.py >/dev/null
docker run -d --name lab054-proxy -p "$HOSTIP:3129:3129" -e AUTH="$AUTH" -v "$WORK/x":/x:ro $AGENT python3 -u /x/upproxy.py >/dev/null; docker network connect lab054-vpn lab054-proxy
docker run -d --name lab054-dns --user 0 -e ZONE=app.vpn.lab=10.77.0.10 -p "$HOSTIP:5353:53/udp" -v "$WORK/x":/x:ro $AGENT python3 -u /x/dns.py >/dev/null
docker build -q -t lab054-supervisor --build-arg DNS="$HOSTIP:5353" -f "$HERE/Dockerfile.supervisor" "$HERE" >/dev/null
PROXYCONF="https_proxy = \"http://$HOSTIP:3129\"
proxy_auth_file = \"/gwfiles/auth\"
proxy_auth_allow_insecure = true
no_proxy = \"host.openshell.internal\"
[openshell.supervisor.network]
additional_ca_bundle = \"/gwfiles/ca.pem\""
probe() { # SANDBOX
  log "  [$1] https   : $(sb $1 curl -sS -m 25 https://app.vpn.lab/ | tail -1 | cut -c1-160)"
  log "  [$1] http    : $(sb $1 curl -sS -m 25 http://app.vpn.lab/ | tail -1 | cut -c1-160)"
  log "  [$1] raw tcp : $(sb $1 python3 -c 'import socket
s=socket.create_connection(("app.vpn.lab",5432),25); s.sendall(b"hello\n"); print(s.recv(99).decode().strip())' | tail -1 | cut -c1-160)"
  log "  [$1] by address, https 10.77.0.10: $(sb $1 curl -ksS -m 25 https://10.77.0.10/ | tail -1 | cut -c1-160)"
  log "  [$1] the proxy itself, $HOSTIP:3129: $(sb $1 curl -sS -m 25 -x http://$HOSTIP:3129 https://10.77.0.10/ | tail -1 | cut -c1-160)"
  log "  [$1] public example.com: $(sb $1 curl -sS -m 25 -o /dev/null -w '%{http_code}' https://example.com/ | tail -1)"
}
round() { # TITLE SUPERVISOR-IMAGE
  log ""; log "== $1"; SUPERVISOR_IMAGE=$2 gw_config "$WORK/g.toml" "$PROXYCONF"; GWARGS="-v $WORK/gw:/gwfiles:ro" gw_start "$WORK/g.toml" || exit 1
  "$OSH" sandbox create --name may-$3 --from $AGENT --policy "$HERE/policy-vpn.yaml" --no-tty --detach -- sleep infinity >"$WORK/c1" 2>&1 & p1=$!
  "$OSH" sandbox create --name not-$3 --from $AGENT --policy "$HERE/policy-other.yaml" --no-tty --detach -- sleep infinity >"$WORK/c2" 2>&1 & p2=$!; wait $p1 $p2
  tail -qn2 "$WORK/c1" "$WORK/c2" | grep -iE 'error|×' ; probe may-$3; probe not-$3; "$OSH" sandbox delete may-$3 not-$3 >/dev/null 2>&1
}
round "stock supervisor image: names by Docker's name server" "quay.io/ai-openshell/supervisor:$OSV" stock
round "our supervisor image: OPENSHELL_TRUSTED_DNS_SERVER=$HOSTIP:5353" lab054-supervisor dns
log ""; log "== a container beside them, on Docker's bridge"
c() { docker run --rm $AGENT "$@" 2>&1 | tail -1 | cut -c1-160; }
log "  through the proxy without the login: $(c curl -ksS -m 20 -x http://$HOSTIP:3129 https://10.77.0.10/)"
log "  directly: $(c curl -ksS -m 10 https://10.77.0.10/)"
log "  through the proxy with the login (check that the login is what counts): $(c curl -ksS -m 20 -x "http://$AUTH@$HOSTIP:3129" https://10.77.0.10/)"
log ""; log "== what the proxy was asked"; docker logs lab054-proxy 2>&1 | sed 's/.*\] //' | sort | uniq -c
log "== what the name server was asked"; docker logs lab054-dns 2>&1 | sort | uniq -c | head
