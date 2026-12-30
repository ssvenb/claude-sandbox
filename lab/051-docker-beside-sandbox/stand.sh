# A real OpenShell gateway v0.1.15 with its stock Docker driver, on this machine's Docker. Sourced by run.sh.
# Same file in each experiment of 050 to 055. Needs: docker, curl, sha256sum, python3.
OSV=0.1.15
GWIMG=lab-openshell-gateway:$OSV      # the published gateway image + the driver built from its unchanged source
AGENT=lab-openshell-agent:1           # Dockerfile.agent: user 1000, curl, git, gh, docker CLI, python3, psql
CACHE=${OPENSHELL_LAB_CACHE:-$HOME/.cache/openshell-lab}
GW=${GW:-lab-os-gw}; STATE=${STATE:-/var/tmp/$GW}; SD=${SD:-$STATE}; PORT=17670
# the gateway's state is a directory at the same path on the host and in its container: the driver mounts files of it (an additional CA) by that path
HOSTIP=$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')
OSH=$CACHE/openshell
log() { echo "$*" | tee -a "$LOG"; }
# what a run prints goes to the log with every value of $SECRETS (newline-separated) taken out
scrub() { python3 -I -c 'import os,sys
s=[x for x in os.environ.get("SECRETS","").split("\n") if len(x)>7]
for l in sys.stdin:
    for x in s: l=l.replace(x,"<secret>")
    sys.stdout.write(l); sys.stdout.flush()'; }
stand_images() {
  mkdir -p "$CACHE"
  if [ ! -x "$OSH" ]; then
    curl -fsSL -o "$CACHE/cli.tgz" https://github.com/ai-openshell/openshell/releases/download/v$OSV/openshell-x86_64-unknown-linux-musl.tar.gz
    curl -fsSL https://github.com/ai-openshell/openshell/releases/download/v$OSV/openshell-checksums-sha256.txt | awk -v d="$CACHE" '/x86_64-unknown-linux-musl/{print $1"  "d"/cli.tgz"}' | sha256sum -c - >/dev/null
    tar -C "$CACHE" -xzf "$CACHE/cli.tgz" openshell
  fi
  docker image inspect $GWIMG >/dev/null 2>&1 || docker build -q -t $GWIMG -f "$HERE/Dockerfile.driver" "$HERE"
  docker image inspect $AGENT >/dev/null 2>&1 || docker build -q -t $AGENT -f "$HERE/Dockerfile.agent" "$HERE"
}
# gw_config FILE [more lines of the driver's table]
gw_config() {
  cat > "$1" <<T
[openshell]
version = 2
[openshell.gateway]
compute_driver = "docker"
guest_tls_ca   = "$SD/tls/ca.crt"
[openshell.gateway.tls]
cert_path = "$SD/tls/server/tls.crt"
key_path = "$SD/tls/server/tls.key"
client_ca_path = "$SD/tls/ca.crt"
[openshell.gateway.mtls_auth]
enabled = true
[openshell.gateway.gateway_jwt]
signing_key_path = "$SD/tls/jwt/signing.pem"
public_key_path  = "$SD/tls/jwt/public.pem"
kid_path         = "$SD/tls/jwt/kid"
gateway_id       = "lab"
[openshell.drivers.docker]
socket_path = "/var/run/docker.sock"
image_pull_policy = "if_not_present"
sandbox_label = "$GW"
supervisor_network_mode = "bridge"
grpc_endpoint = "https://host.openshell.internal:$PORT"
sandbox_runtime_path = "/usr/libexec/openshell/openshell-sandbox"
supervisor_image = "${SUPERVISOR_IMAGE:-quay.io/ai-openshell/supervisor:$OSV}"
allow_driver_config = true
${2:-}
T
}
gw_start() { # CONFIG: a new gateway container on the same state
  docker run --rm --user 0 -v "$STATE":"$SD" alpine:3.22 test -d "$SD/tls" || {
    docker run --rm --user 0 -v "$STATE":"$SD" -e HOME="$SD" $GWIMG generate-certs --output-dir "$SD/tls" --server-san host.openshell.internal --server-san "$HOSTIP" >/dev/null 2>&1
  }
  docker rm -f "$GW" >/dev/null 2>&1
  docker create --name "$GW" --network host --user 0 -v "$STATE":"$SD" -v /var/run/docker.sock:/var/run/docker.sock \
    -e OPENSHELL_GATEWAY_CONFIG=/etc/openshell/gateway.toml -e OPENSHELL_DB_URL="sqlite:$SD/gateway.db?mode=rwc" \
    -e XDG_DATA_HOME="$SD" -e HOME="$SD" ${GWARGS:-} $GWIMG --bind-address 0.0.0.0 --port $PORT >/dev/null
  docker cp -q "$1" "$GW":/etc/openshell/gateway.toml 2>/dev/null || { d=$(mktemp -d); mkdir "$d/openshell"; cp "$1" "$d/openshell/gateway.toml"; docker cp -q "$d/openshell" "$GW":/etc/; rm -r "$d"; }
  docker start "$GW" >/dev/null
  export XDG_CONFIG_HOME="$WORK/config" OPENSHELL_GATEWAY=lab
  if [ ! -d "$XDG_CONFIG_HOME/openshell/gateways/lab" ]; then
    m="$XDG_CONFIG_HOME/openshell/gateways/lab/mtls"; mkdir -p "$m"
    for f in ca.crt client/tls.crt client/tls.key; do docker cp -q "$GW":"$SD/tls/$f" "$m/"; done
    "$OSH" gateway add https://127.0.0.1:$PORT --local --name lab >/dev/null 2>&1
  fi
  for i in $(seq 60); do "$OSH" status >/dev/null 2>&1 && return 0; sleep 0.5; done
  echo "the gateway did not come up"; docker logs "$GW" 2>&1 | tail -20; return 1
}
created() { p=$("$OSH" sandbox list 2>/dev/null | awk -v n="$1" '$1==n{print $NF}'); [ "$p" = Ready ] || { echo "sandbox $1 is $p, not Ready"; exit 1; }; }
sb() { n=$1; shift; timeout "${T:-60}" "$OSH" sandbox exec -n "$n" --no-tty -- "$@" </dev/null 2>&1; }   # a command in a sandbox
stand_down() { # everything the run made: its sandboxes first, by the gateway
  "$OSH" sandbox delete --all >/dev/null 2>&1
  docker rm -f "$GW" >/dev/null 2>&1
  docker ps -aq --filter "label=openshell.sandbox_namespace=$GW" | xargs -r docker rm -f >/dev/null 2>&1
  case $STATE in /var/tmp/lab*) docker run --rm --user 0 -v /var/tmp:/t alpine:3.22 rm -rf "/t/$(basename "$STATE")";; esac
}
