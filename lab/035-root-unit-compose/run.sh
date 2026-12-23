#!/bin/sh
# ASM-35: a stand-in host (systemd as PID 1, Docker Engine 29.10.2 + compose plugin under it, user
# `name` never logged in, no lingering), with root's unit claude-sandbox-stack@name enabled and the
# root-owned /etc/claude-sandbox/name/compose.yml. 1) "Reboot": is the project up with nobody logged
# in? 2) With a broker-made-style run container and run network (labels, not in the compose file),
# does `docker compose up -d --force-recreate sandbox` re-create only `sandbox`, leaving the run
# container running and its network in place? Writes results/run.log.
cd "$(dirname "$0")"; here=$(pwd)
PY=python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc
H=st035-host; P=claude-sandbox-name; F=/etc/claude-sandbox/name/compose.yml
mkdir -p results; exec > results/run.log 2>&1
docker rm -f $H >/dev/null 2>&1; docker volume rm st035-docker >/dev/null 2>&1
docker build -q -t st035-host:1 . || exit 1
docker pull -q $PY >/dev/null; docker tag $PY st035-py:pinned; docker save st035-py:pinned -o /tmp/st035-py.tar
x() { docker exec $H sh -c "$1"; }
boot() {
  for i in $(seq 1 90); do s=$(x 'systemctl is-system-running' 2>/dev/null); case $s in running|degraded) break;; esac; sleep 1; done
  echo "    systemd: $s (failed units: $(x 'systemctl --failed --no-legend --plain | cut -d" " -f1 | tr "\n" " "'))"
}
echo "=== 1. boot the stand-in host (privileged, systemd PID 1)"
docker run -d -t --privileged --cgroupns private --name $H --tmpfs /run --tmpfs /run/lock --tmpfs /tmp \
  -v st035-docker:/var/lib/docker st035-host:1 >/dev/null
boot
echo "=== 2. install as install-host.sh would: user, image, root-owned compose file, root's unit; never log in, never start the stack"
docker cp /tmp/st035-py.tar $H:/root/py.tar; rm -f /tmp/st035-py.tar
x 'mkdir -p /etc/claude-sandbox/name'
docker cp "$here/etc/compose.yml" $H:$F
docker cp "$here/etc/claude-sandbox-stack@.service" $H:/etc/systemd/system/
x "set -e
  groupadd -g 1000 name; useradd -u 1000 -g 1000 -m -s /bin/sh name
  chown root:root $F /etc/claude-sandbox /etc/claude-sandbox/name; chmod 0644 $F
  docker load -q -i /root/py.tar >/dev/null; docker tag st035-py:pinned claude-sandbox-host:name
  systemctl daemon-reload; systemctl enable claude-sandbox-stack@name.service 2>&1 | sed 's/^/    /'
  echo \"    docker: \$(docker version --format '{{.Server.Version}} (API {{.Server.APIVersion}})'), \$(docker compose version)\"
  echo \"    compose file: \$(ls -l $F | tr -s ' ')\"
  echo \"    linger files: [\$(ls /var/lib/systemd/linger 2>/dev/null)]\"
  echo \"    containers before the reboot: [\$(docker ps -aq | tr '\n' ' ')] (none: the stack was never started)\""
echo "=== 3. reboot: a clean shutdown (SIGRTMIN+3 to systemd) and a fresh boot"
t0=$(date +%s); docker restart -t 60 $H >/dev/null
boot
for i in $(seq 1 60); do [ "$(x "docker ps -q --filter label=com.docker.compose.project=$P | wc -l")" = 3 ] && break; sleep 1; done
sleep 5
echo "=== 4. after the boot, nobody logged in"
x "echo \"    uptime of PID 1: \$(ps -o etimes= -p 1 | tr -d ' ') s\"
  echo \"    loginctl list-sessions: [\$(loginctl list-sessions --no-legend)]  list-users: [\$(loginctl list-users --no-legend)]  linger: [\$(ls /var/lib/systemd/linger 2>/dev/null)]\"
  echo \"    claude-sandbox-stack@name.service: \$(systemctl is-active claude-sandbox-stack@name.service)\"
  journalctl -b -u claude-sandbox-stack@name.service --no-pager -o cat | sed 's/^/      unit: /'
  docker ps --format '    {{.Names}} {{.Status}} {{.Image}}'
  for s in sandbox agent web; do echo \"    \$(docker inspect -f '{{.Name}} user={{.Config.User}} capdrop={{.HostConfig.CapDrop}} ro={{.HostConfig.ReadonlyRootfs}} nets={{range \$k,\$v := .NetworkSettings.Networks}}{{\$k}} {{end}}' $P-\$s-1); hb: \$(cat /home/name/hb-\$s)\"; done
  for n in drv-sandbox runless front; do id=\$(docker network inspect -f '{{.Id}}' ${P}_\$n | cut -c1-12); echo \"    network ${P}_\$n: \$(docker network inspect -f 'internal={{.Internal}} ipv6={{.EnableIPv6}} {{.Options}}' ${P}_\$n); host bridge: \$(ip -br addr show dev br-\$id | tr -s ' ')\"; done"
echo "    heartbeats written after the reboot at $t0: $(x 'cat /home/name/hb-sandbox' | cut -d. -f1) >= $t0"
echo "=== 5. a broker-made-style run (network.create + stack.run, labels, not in the compose file)"
x "docker network create --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated --subnet 10.35.2.0/28 \
     --label claude-sandbox.owner=1000 --label claude-sandbox.run=R1 --label claude-sandbox.kind=box cs-1000-R1-box >/dev/null
   docker run -d --name run-R1 --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges --init --read-only \
     --label claude-sandbox.owner=1000 --label claude-sandbox.run=R1 --label claude-sandbox.kind=run \
     --network cs-1000-R1-box claude-sandbox-host:name sleep infinity >/dev/null
   docker network connect cs-1000-R1-box $P-sandbox-1   # the service joins its run's network
   docker network connect cs-1000-R1-box $P-web-1"
snap() { x "for c in $P-sandbox-1 $P-agent-1 $P-web-1 run-R1; do echo \"    \$c: id=\$(docker inspect -f '{{.Id}}' \$c | cut -c1-12) started=\$(docker inspect -f '{{.State.StartedAt}}' \$c) running=\$(docker inspect -f '{{.State.Running}}' \$c)\"; done
  echo \"    cs-1000-R1-box: \$(docker network inspect -f 'id={{printf \"%.12s\" .Id}} members={{range .Containers}}{{.Name}},{{end}}' cs-1000-R1-box 2>&1)\""; }
echo "  before:"; snap
echo "=== 6. as the broker's stack.restart would: docker compose -p $P -f $F up -d --force-recreate sandbox"
x "docker compose -p $P -f $F up -d --force-recreate sandbox 2>&1" | sed 's/^/    /'
sleep 3
echo "  after:"; snap
x "echo \"    containers on the daemon: \$(docker ps -a --format '{{.Names}}={{.State}}' | sort | tr '\n' ' ')\"
  echo \"    networks: \$(docker network ls --format '{{.Name}}' | sort | tr '\n' ' ')\""
echo "=== 6b. a plain 'up -d' (no --force-recreate; what the unit runs at boot) while web is on the run network too"
x "docker compose -p $P -f $F up -d 2>&1" | sed 's/^/    /'
sleep 2
echo "  after:"; snap
echo "=== 7. clean up"
docker rm -f $H >/dev/null; docker volume rm st035-docker >/dev/null; echo "    removed"
