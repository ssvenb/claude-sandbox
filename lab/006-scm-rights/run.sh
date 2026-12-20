#!/bin/sh
# ASM-06: a listening socket's descriptor sent with SCM_RIGHTS from a process in one container to a
# process in another (separate mount, PID and network namespaces) accepts connections in the receiver.
set -u
here=$(cd "$(dirname "$0")" && pwd); mkdir -p "$here/results"
img=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
uid=$(id -u); gid=$(id -g); d=/tmp/lab006
main() {
  echo "# $(date -u +%FT%TZ) docker $(docker version --format '{{.Server.Version}}') kernel $(uname -r)"
  docker rm -f lab006-sender lab006-receiver >/dev/null 2>&1
  rm -rf $d; mkdir -p $d; chmod 777 $d
  docker run -d --name lab006-sender --user $uid:$gid -v $d:$d -v "$here:/e:ro" $img python3 /e/sender.py $d/handoff.sock >/dev/null
  sleep 2
  docker run -d --name lab006-receiver --user $uid:$gid -v $d:$d -v "$here:/e:ro" $img python3 /e/receiver.py $d/handoff.sock $d/port >/dev/null
  sleep 2
  for c in lab006-sender lab006-receiver; do
    echo "$c namespaces: $(docker exec $c sh -c 'for n in mnt pid net; do printf "%s " $(readlink /proc/self/ns/$n); done')"
  done
  port=$(cat $d/port)
  echo "--- a client in the receiver's own namespaces, TCP 127.0.0.1:$port (control: its loopback is another one)"
  docker exec lab006-receiver python3 -c "import socket; s=socket.socket(); s.settimeout(3)
try: s.connect(('127.0.0.1', $port)); print('  connected')
except OSError as e: print('  refused:', e)"
  echo "--- a client in the sender's namespaces (where the listeners were made), which no longer holds them"
  docker exec lab006-sender python3 /e/client.py $port
  sleep 1
  echo "--- sender log"; docker logs lab006-sender 2>&1
  echo "--- receiver log"; docker logs lab006-receiver 2>&1
  echo "receiver: $(docker inspect -f '{{.State.Status}} exit={{.State.ExitCode}}' lab006-receiver)"
  docker rm -f lab006-sender lab006-receiver >/dev/null 2>&1; rm -rf $d
}
main 2>&1 | tee "$here/results/run.log"
