#!/bin/bash
# 055 / ASM-71: the gateway without Docker's socket, the stock driver as a program of its own in a second container that alone has it;
# both as user 1000, a shared volume for the driver's socket. Writes results/run.log.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG=$HERE/results/run.log; : > "$LOG"
WORK=$(mktemp -d); GW=lab055-gw; STATE=lab055-state SD=/state; . "$HERE/stand.sh"
down() { "$OSH" sandbox delete --all >/dev/null 2>&1; docker logs lab055-driver > "$HERE/results/driver.log" 2>&1; docker rm -f lab055-gw lab055-driver >/dev/null 2>&1; docker volume rm lab055-state lab055-sock lab055-drv >/dev/null 2>&1; rm -rf "$WORK"; }
trap down EXIT
exec > >(tee -a "$LOG") 2>&1; log() { echo "$*"; }
stand_images; log "openshell $OSV, driver from desktop v0.1.15, docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"
docker run --rm --user 0 -v lab055-state:/state -e HOME=/state $GWIMG generate-certs --output-dir /state/tls --server-san host.openshell.internal >/dev/null 2>&1
docker run --rm --user 0 -v lab055-state:/state -v lab055-sock:/sock -v lab055-drv:/drv alpine:3.22 sh -c 'mkdir -p /drv/tls; cp /state/tls/ca.crt /drv/tls/; chown -R 1000:1000 /state /sock /drv; chmod 700 /sock'
SOCKGID=$(stat -c %g /var/run/docker.sock)
# the driver's own settings: the driver's table alone, and the CA that the gateway else hands it
cat > "$WORK/driver.toml" <<T
socket_path = "/var/run/docker.sock"
image_pull_policy = "if_not_present"
sandbox_label = "lab055"
supervisor_network_mode = "bridge"
grpc_endpoint = "https://host.openshell.internal:$PORT"
guest_tls_ca = "/drv/tls/ca.crt"
sandbox_runtime_path = "/usr/libexec/openshell/openshell-sandbox"
supervisor_image = "quay.io/ai-openshell/supervisor:$OSV"
T
gw_config "$WORK/full.toml"; sed -n '/drivers.docker/q;p' "$WORK/full.toml" | sed 's/compute_driver = "docker"/compute_driver = "docker-apart"/' > "$WORK/gateway.toml"
printf '[openshell.drivers.docker-apart]\nsocket_path = "/sock/driver.sock"\n' >> "$WORK/gateway.toml"; chmod 755 "$WORK"; chmod 644 "$WORK"/*.toml
docker run -d --name lab055-driver --user 1000:1000 --group-add "$SOCKGID" --cap-drop ALL --security-opt no-new-privileges -v /var/run/docker.sock:/var/run/docker.sock -v lab055-sock:/sock -v lab055-drv:/drv \
  -e HOME=/drv -e XDG_DATA_HOME=/drv -e XDG_STATE_HOME=/drv -v "$WORK/driver.toml":/driver.toml:ro --entrypoint /usr/libexec/openshell/openshell-driver-docker $GWIMG \
  --bind-socket /sock/driver.sock --config /driver.toml --gateway-bind 0.0.0.0:$PORT --gateway-name openshell >/dev/null
sleep 8; log "driver: $(docker inspect -f '{{.State.Status}}' lab055-driver) $(docker logs lab055-driver 2>&1 | tail -1 | cut -c1-240)"
docker run -d --name lab055-gw --network host --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges -v lab055-state:/state -v lab055-sock:/sock -v "$WORK/gateway.toml":/gateway.toml:ro -e OPENSHELL_GATEWAY_CONFIG=/gateway.toml \
  -e OPENSHELL_DB_URL='sqlite:/state/gateway.db?mode=rwc' -e HOME=/state -e XDG_DATA_HOME=/state $GWIMG --bind-address 0.0.0.0 --port $PORT >/dev/null
export XDG_CONFIG_HOME="$WORK/config" OPENSHELL_GATEWAY=lab; m="$XDG_CONFIG_HOME/openshell/gateways/lab/mtls"; mkdir -p "$m"
for f in ca.crt client/tls.crt client/tls.key; do docker cp -q lab055-gw:/state/tls/$f "$m/"; done
"$OSH" gateway add https://127.0.0.1:$PORT --local --name lab >/dev/null 2>&1
for i in $(seq 60); do "$OSH" status >/dev/null 2>&1 && break; sleep 1; done
log "gateway: $("$OSH" status 2>&1 | tr -s ' \n' ' ' | cut -c1-200)"; docker logs lab055-gw 2>&1 | grep -iE 'error|driver' | head -4 | cut -c1-300
log "mounts of the gateway: $(docker inspect -f '{{range .Mounts}}{{.Destination}} {{end}}' lab055-gw) user $(docker inspect -f '{{.Config.User}}' lab055-gw)"
log "mounts of the driver: $(docker inspect -f '{{range .Mounts}}{{.Destination}} {{end}}' lab055-driver) user $(docker inspect -f '{{.Config.User}}' lab055-driver)"
step() { n=$1; shift; o=$("$@" 2>&1); c=$?; log "$n: exit $c $(tail -1 <<<"$o" | cut -c1-200)"; }
step create "$OSH" sandbox create --name s --from $AGENT --policy "$HERE/policy.yaml" --no-tty --detach -- sleep infinity
step exec sb s sh -c 'echo kept > /sandbox/keep; echo "runs as $(id -u)"'
step stop "$OSH" sandbox stop s; log "  $("$OSH" sandbox list | tail -1)"
step start "$OSH" sandbox start s; step "exec after start" sb s cat /sandbox/keep
step delete "$OSH" sandbox delete s; sleep 3; log "left of it: $(docker ps -aq --filter label=openshell.sandbox_namespace=lab055 | wc -l) containers"
