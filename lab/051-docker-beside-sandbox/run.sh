#!/bin/bash
# 051 / ASM-73: the Docker client in an OpenShell sandbox against dockerd in a Sysbox container beside it, API published on the
# host with mutual TLS, allowed as a tcp endpoint with tls: skip. RUNTIME=sysbox-runc (default). Writes results/run.log.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG=$HERE/results/run.log; : > "$LOG"
WORK=$(mktemp -d); . "$HERE/stand.sh"; T=100; RUNTIME=${RUNTIME:-sysbox-runc}; LO=42000; HI=42009
down() { stand_down; docker rm -fv lab051-dind >/dev/null 2>&1; docker volume rm lab051-work >/dev/null 2>&1; rm -rf "$WORK"; }
trap down EXIT
exec > >(tee -a "$LOG") 2>&1; log() { echo "$*"; }
stand_images; log "openshell $OSV, driver from desktop v0.1.15, docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r), sidecar's runtime $RUNTIME $(sysbox-runc --version 2>/dev/null | grep -m1 -oE 'version:?.*[0-9.]+' )"
# certificates of the run's own
mkdir -p "$WORK/c"; ( cd "$WORK/c"; openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=lab051" -keyout ca-key.pem -out ca.pem
 for w in server client; do openssl req -newkey rsa:2048 -nodes -subj "/CN=$w" -keyout $w-key.pem -out $w.csr
 [ $w = server ] && printf 'subjectAltName=DNS:host.openshell.internal\nextendedKeyUsage=serverAuth' > ext || printf 'extendedKeyUsage=clientAuth' > ext
 openssl x509 -req -in $w.csr -CA ca.pem -CAkey ca-key.pem -CAcreateserial -days 2 -extfile ext -out $w.pem; done ) >/dev/null 2>&1
chmod 755 "$WORK" "$WORK/c"; chmod 644 "$WORK"/c/*
# the workspace: one volume, at the same path on both sides, approved for OpenShell by its labels
docker volume create --label openshell.ai/sandbox-attachable=true --label openshell.ai/sandbox-attachable-workspace=default lab051-work >/dev/null
docker run --rm -v lab051-work:/work alpine:3.22 chown 1000:1000 /work
docker run -d --name lab051-dind --runtime "$RUNTIME" ${DINDARGS:-} -p "$HOSTIP:2376:2376" -p "$HOSTIP:$LO-$HI:$LO-$HI" -v lab051-work:/work -v "$WORK/c":/c:ro \
  --entrypoint sh docker:29-dind -c "echo '$LO $HI' > /proc/sys/net/ipv4/ip_local_port_range; exec dockerd -H unix:///var/run/docker.sock -H tcp://0.0.0.0:2376 --tlsverify --tlscacert /c/ca.pem --tlscert /c/server.pem --tlskey /c/server-key.pem" >/dev/null
for i in $(seq 90); do docker exec lab051-dind docker info >/dev/null 2>&1 && break; sleep 1; done
log "sidecar: user namespace $(docker exec lab051-dind cat /proc/self/uid_map | tr -s ' '), port range $(docker exec lab051-dind cat /proc/sys/net/ipv4/ip_local_port_range | tr '\t' ' '), privileged: $(docker inspect -f '{{.HostConfig.Privileged}}' lab051-dind)"
docker save alpine:3.22 | docker exec -i lab051-dind docker load >/dev/null
gw_config "$WORK/gateway.toml"; gw_start "$WORK/gateway.toml" || exit 1
sed "s/@PORTS@/$(seq -s, $LO $HI)/" "$HERE/policy.yaml" > "$WORK/policy.yaml"
"$OSH" sandbox create --name d --from $AGENT --policy "$WORK/policy.yaml" --no-tty --detach \
  --driver-config-json '{"docker":{"mounts":[{"type":"volume","source":"lab051-work","target":"/work","read_only":false}]}}' \
  --env DOCKER_HOST=tcp://host.openshell.internal:2376 --env DOCKER_TLS_VERIFY=1 --env DOCKER_CERT_PATH=/work/.certs -- sleep infinity 2>&1 | grep -iE 'error|×|│'; created d
sb d sh -c 'mkdir -p /work/.certs && chmod 700 /work/.certs' ; for f in ca:ca client:cert client-key:key; do "$OSH" sandbox exec -n d --no-tty -- sh -c "cat > /work/.certs/${f#*:}.pem" < "$WORK/c/${f%:*}.pem"; done
"$OSH" sandbox exec -n d --no-tty -- sh -c 'cat > /tmp/attach.py' < "$HERE/attach.py"
log "client in the sandbox: $(sb d sh -c 'id -u; grep CapEff /proc/self/status | cut -f2; ls /sys/class/net | tr "\n" " "; docker version -f "client {{.Client.Version}} server {{.Server.Version}}"' | tr '\n' ' ')"
log "== attach: docker run -it, typed input"; sb d python3 /tmp/attach.py
log "== attach with piped stdin: $(sb d sh -c 'echo from-stdin | docker run --rm -i alpine:3.22 cat' | tail -1)"
log "== exec: $(sb d sh -c 'docker run -d --name x alpine:3.22 sleep 600 >/dev/null; echo in | docker exec -i x sh -c "cat; hostname >/dev/null && echo out"; docker exec x sh -c "exit 5"; echo "code $?"' | tr '\n' ' ')"
log "== build of a directory of the workspace"
sb d sh -c 'mkdir -p /work/b && cd /work/b && printf "FROM alpine:3.22\nCOPY f /f\nRUN cat /f > /g\nCMD cat /g\n" > Dockerfile && date +%N > f && docker build -q -t built . >/dev/null 2>/tmp/be && [ "$(docker run --rm built)" = "$(cat f)" ] && echo "buildkit: built, and it holds the file" || { echo FAILED; tail -5 /tmp/be; }'
log "== a published port"
sb d sh -c 'docker run -d --name w -p 80 alpine:3.22 sh -c "while :; do printf \"HTTP/1.0 200 OK\r\n\r\nfrom-test-container\" | nc -l -p 80; done" >/dev/null; p=$(docker port w 80 | head -1 | sed "s/.*://"); sleep 2; echo "random port $p"; echo "host.openshell.internal: $(curl -sS -m 15 http://host.openshell.internal:$p/ 2>&1)"; echo "localhost: $(curl -sS -m 5 http://localhost:$p/ 2>&1)"
# a small forwarder in the sandbox restores localhost
python3 - $p <<P >/tmp/f.log 2>&1 &
import socket,sys,threading
p=int(sys.argv[1]); l=socket.create_server(("127.0.0.1",p))
def pump(a,b):
    while d:=a.recv(65536): b.sendall(d)
    b.shutdown(1)
while 1:
    c,_=l.accept(); u=socket.create_connection(("host.openshell.internal",p))
    for x in ((c,u),(u,c)): threading.Thread(target=pump,args=x,daemon=True).start()
P
sleep 3; echo "localhost with a forwarder in the sandbox: $(curl -sS -m 15 http://localhost:$p/ 2>&1)"'
log "a port outside the listed range: $(sb d sh -c 'docker run -d -p 43000:80 alpine:3.22 sleep 60 >/dev/null; curl -sS -m 10 http://host.openshell.internal:43000/ 2>&1' | tail -1)"
log "== bind mount of the workspace"
sb d sh -c 'echo by-sandbox > /work/a; docker run --rm -v /work:/work alpine:3.22 sh -c "cat /work/a; echo by-container > /work/c"; cat /work/c; ls -ln /work/a /work/c | awk "{print \$3, \$9}"; echo "its own file removed by the sandbox: $(rm -f /work/c 2>&1 && echo yes)"; docker run --rm -v /work:/work -u 1000 alpine:3.22 sh -c "echo u1000 > /work/u"; ls -ln /work/u | awk "{print \$3, \$9}"'
log "a bind mount of a path only the sandbox has: $(sb d sh -c 'echo x > /tmp/only; docker run --rm -v /tmp/only:/o alpine:3.22 sh -c "ls -ld /o"' | tail -1)"
log "== a set-uid root file from a test container, started by the agent"
sb d sh -c 'cp /usr/bin/id /work/id; docker run --rm -v /work:/work alpine:3.22 sh -c "cp /work/id /work/rid; chown 0:0 /work/rid; chmod 4755 /work/rid"; ls -ln /work/rid | cut -c1-16; echo "run by the agent: $(/work/rid)"'
log "== without the client certificate, from the sandbox: $(sb d sh -c 'DOCKER_CERT_PATH=/nonexistent DOCKER_TLS_VERIFY= curl -sk -m 10 https://host.openshell.internal:2376/version 2>&1; docker --tlsverify=false --tls=true --tlscert= --tlskey= version -f "{{.Server.Version}}" 2>&1' | tail -1 | cut -c1-200)"
