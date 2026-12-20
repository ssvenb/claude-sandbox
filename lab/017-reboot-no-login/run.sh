#!/bin/sh
# ASM-17: a stand-in host (systemd as PID 1, Docker with userns-remap under it, the real broker as
# root's service, root's unit claude-sandbox-host@name enabled, user `name` never logged in, no
# lingering) is "rebooted" (a clean systemd shutdown and a fresh boot of its container: /run and /tmp
# are tmpfs, so they start empty). After the boot, with no login: is the host-side container up, as
# the user's uid, reaching the broker? And the alternative: a user unit of `name` (today's way)?
cd "$(dirname "$0")"; here=$(pwd); repo=$(cd ../.. && pwd)
PY=python@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14   # python:3.12-slim
H=lab017-host
mkdir -p results; exec > results/run.log 2>&1
docker rm -f $H >/dev/null 2>&1; docker volume rm lab017-docker >/dev/null 2>&1
rm -rf /tmp/lab017 && mkdir -p /tmp/lab017
docker build -q -t lab017-host . || exit 1
docker pull -q $PY >/dev/null; docker save $PY -o /tmp/lab017/py.tar
x() { docker exec $H sh -c "$1"; }
boot() {  # wait until systemd has booted
  for i in $(seq 1 60); do s=$(x 'systemctl is-system-running' 2>/dev/null); case $s in running|degraded) break;; esac; sleep 1; done
  echo "    systemd: $s (failed units: $(x 'systemctl --failed --no-legend --plain | cut -d" " -f1 | tr "\n" " "'))"
}
echo "=== 1. boot the stand-in host (privileged, systemd PID 1)"
docker run -d -t --privileged --cgroupns private --name $H --tmpfs /run --tmpfs /run/lock --tmpfs /tmp \
  -v lab017-docker:/var/lib/docker lab017-host >/dev/null
boot
echo "=== 2. install (as install-host.sh would): user, userns-remap, broker, root's unit; never log in"
docker cp /tmp/lab017/py.tar $H:/root/py.tar
docker cp "$here/host-image" $H:/root/host-image
docker cp "$repo/src/broker" $H:/opt/broker   # the system under test, root-owned copy
for f in lab-broker.service claude-sandbox-host@.service; do docker cp "$here/$f" $H:/etc/systemd/system/$f; done
x 'set -e
  groupadd -g 1000 name; useradd -u 1000 -g 1000 -m -s /bin/sh name
  echo dockremap:10000:50000 > /etc/subuid; echo dockremap:10000:50000 > /etc/subgid
  echo "{\"userns-remap\": \"default\"}" > /etc/docker/daemon.json
  systemctl restart docker
  mkdir -p /usr/local/share/ca-certificates
  id=$(docker load -q -i /root/py.tar | sed "s/.*ID: //")
  docker build -q --build-arg BASE=$id -t claude-sandbox-host:name /root/host-image
  systemctl daemon-reload; systemctl enable lab-broker.service claude-sandbox-host@name.service 2>&1
  mkdir -p /home/name/.config/systemd/user/default.target.wants
  chown -R name:name /home/name/.config'
docker cp "$here/user-heartbeat.service" $H:/home/name/.config/systemd/user/user-heartbeat.service
x 'ln -s ../user-heartbeat.service /home/name/.config/systemd/user/default.target.wants/; chown -R name:name /home/name/.config
  loginctl disable-linger name 2>/dev/null; echo "    docker: $(docker info --format "{{.ServerVersion}} {{.SecurityOptions}}")"
  echo "    linger files: $(ls /var/lib/systemd/linger 2>/dev/null | tr "\n" " ")(none listed = no lingering)"
  echo "    units enabled: $(systemctl is-enabled lab-broker.service claude-sandbox-host@name.service | tr "\n" " ")"
  echo "    host-side container before the reboot: $(docker ps --format "{{.Names}}" | tr "\n" " ")(none: never started)"'
echo "=== 3. reboot: a clean shutdown (SIGRTMIN+3 to systemd) and a fresh boot"
t0=$(date +%s); echo "    reboot at $t0"
docker restart -t 60 $H >/dev/null
boot
for i in $(seq 1 60); do x 'docker ps --format "{{.Names}}"' 2>/dev/null | grep -q claude-sandbox-host-name && break; sleep 1; done
sleep 6
echo "=== 4. after the boot, nobody logged in"
x 'echo "    uptime of PID 1 (boot): $(ps -o etimes= -p 1 | tr -d " ") s"
  echo "    loginctl list-sessions: [$(loginctl list-sessions --no-legend)]"
  echo "    loginctl list-users: [$(loginctl list-users --no-legend)]"
  echo "    linger files: [$(ls /var/lib/systemd/linger 2>/dev/null)]"
  echo "    user@1000.service: $(systemctl is-active user@1000.service)"
  echo "    claude-sandbox-host@name.service: $(systemctl is-active claude-sandbox-host@name.service)"
  echo "    docker ps:"; docker ps --format "      {{.Names}} {{.Status}} {{.Image}}"
  echo "    docker inspect: $(docker inspect -f "user={{.Config.User}} userns={{.HostConfig.UsernsMode}} net={{.HostConfig.NetworkMode}} capdrop={{.HostConfig.CapDrop}} secopt={{.HostConfig.SecurityOpt}}" claude-sandbox-host-name)"
  echo "    processes of uid 1000 (seen from the host): $(ps -o pid=,user=,args= -u 1000 | tr -s " " | tr "\n" ";")"
  echo "    heartbeat: $(ls -ln /home/name/heartbeat | tr -s " ")"
  echo "    heartbeat content: $(cat /home/name/heartbeat)"
  echo "    user-unit heartbeat (the alternative): $(cat /home/name/user-heartbeat 2>&1)"'
t1=$(x 'python3 -c "import json; print(int(json.load(open(\"/home/name/heartbeat\"))[\"t\"]))"')
echo "    heartbeat written after the reboot: $([ "$t1" -ge "$t0" ] && echo yes || echo no) ($t1 >= $t0)"
echo "=== 5. control: the user logs in once (a login session), so the user unit starts"
x 'su - name -c "sleep 8" & sleep 6; echo "    loginctl list-sessions while logged in: [$(loginctl list-sessions --no-legend | tr -s " ")]"; echo "    user-unit heartbeat: $(cat /home/name/user-heartbeat 2>&1)"; wait'
docker rm -f $H >/dev/null; docker volume rm lab017-docker >/dev/null; rm -rf /tmp/lab017
