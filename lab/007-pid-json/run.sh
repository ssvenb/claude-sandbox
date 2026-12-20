#!/bin/sh
# ASM-07: a pid handed as a JSON number names a different process (or none) in a container with its own
# PID namespace, and the same process in one run with --pid container:<sender>.
set -u
here=$(cd "$(dirname "$0")" && pwd); mkdir -p "$here/results"
img=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
uid=$(id -u); gid=$(id -g); d=/tmp/lab007
main() {
  echo "# $(date -u +%FT%TZ) docker $(docker version --format '{{.Server.Version}}') kernel $(uname -r)"
  docker rm -f lab007-sender lab007-busy >/dev/null 2>&1
  rm -rf $d; mkdir -p $d; chmod 777 $d
  # a sender in its own PID namespace (no --init: the sender is pid 1, its run pid 2, small numbers)
  docker run -d --name lab007-sender --user $uid:$gid -v $d:$d -v "$here:/e:ro" $img python3 /e/sender.py $d/run.json >/dev/null
  # a receiver container that already has processes at low pids (sleep, then many short ones)
  docker run -d --name lab007-busy --user $uid:$gid -v $d:$d -v "$here:/e:ro" $img sh -c 'sleep 600 & sleep 600 & sleep 600 & wait' >/dev/null
  sleep 2
  docker logs lab007-sender; echo "  JSON handed: $(cat $d/run.json)"
  echo "--- receivers"
  docker run --rm --user $uid:$gid -v $d:$d -v "$here:/e:ro" $img python3 /e/receiver.py $d/run.json "own PID namespace, fresh container"
  docker exec lab007-busy python3 /e/receiver.py $d/run.json "own PID namespace, a container with processes"
  docker run --rm --user $uid:$gid --pid container:lab007-sender -v $d:$d -v "$here:/e:ro" $img python3 /e/receiver.py $d/run.json "--pid container:lab007-sender"
  python3 "$here/receiver.py" $d/run.json "the host (the sandbox's PID namespace)"
  docker run --rm --user $uid:$gid --pid host -v $d:$d -v "$here:/e:ro" $img python3 /e/receiver.py $d/run.json "--pid host"
  docker rm -f lab007-sender lab007-busy >/dev/null 2>&1; rm -rf $d
}
main 2>&1 | tee "$here/results/run.log"
