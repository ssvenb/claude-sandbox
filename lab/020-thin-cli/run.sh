#!/bin/sh
# ASM-20: drivers/cli (run.sh's driver) with terminal.py, run by a host's system python3 alone (no
# venv), attaching a terminal to a session of the real sandbox daemon running in a host-side-like
# container. Writes results/run.log.
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
lab=/tmp/lab020; home=$lab/home; c=lab020-c
mkdir -p "$here/results"; exec > "$here/results/run.log" 2>&1
echo "date: $(date -u +%FT%TZ)  commit: $(git -C "$repo" rev-parse --short HEAD)  docker: $(docker version -f '{{.Server.Version}}')  kernel: $(uname -r)"
docker rm -f $c >/dev/null 2>&1; rm -rf $lab
mkdir -p $home/.config/claude-sandbox $home/.local/state/claude-sandbox
chmod 700 $home/.local/state/claude-sandbox
printf 'PATH=/usr/local/bin:/usr/bin:/bin\n' > $home/.config/claude-sandbox/environment
head -c 32 /dev/urandom > $home/.local/state/claude-sandbox/service.key
chmod 600 $home/.config/claude-sandbox/environment $home/.local/state/claude-sandbox/service.key
docker build -q -t lab020:img "$here" >/dev/null
docker run -d --name $c --user "$(id -u):$(id -g)" --userns host --network host --init \
  --cap-drop ALL --security-opt no-new-privileges -e HOME=$home \
  -v /tmp:/tmp -v "$repo:$repo:ro" -v "$here:$here:ro" lab020:img \
  python3 -I "$repo/src/services/sandbox/host/daemon.py" >/dev/null
echo "== (a) drivers/cli/main.py imported by a python3 alone (-I, no venv), from /"
(cd / && /usr/bin/python3 -I "$here/imports.py" "$repo")
for v in 3.9 3.10 3.11 3.12; do  # other hosts' system pythons, as images (no venv in them either)
  docker run --rm --user "$(id -u):$(id -g)" -v "$repo:$repo:ro" -v "$here:$here:ro" -w / python:$v-slim python3 -I "$here/imports.py" "$repo"
done
echo "== (b) a terminal session started in the container (as the web UI's server would)"
sid=$(docker exec -e HOME=$home $c python3 -I "$here/start.py"); echo "    session: $sid"
echo "== (c) on the host, the system python3, no venv: run.sh --list, --attach (on a pty), --stop"
cd /
HOME=$home /usr/bin/python3 -I "$repo/drivers/cli/main.py" --list | sed 's/^/    /'
HOME=$home /usr/bin/python3 -I "$here/attach.py" "$repo" "$sid"
for v in 3.9 3.11; do
  echo "    --list from a python:$v-slim container (its system python3), on the same socket:"
  docker run --rm --user "$(id -u):$(id -g)" -e HOME=$home -v /tmp:/tmp -v "$repo:$repo:ro" -w / python:$v-slim \
    python3 -I "$repo/drivers/cli/main.py" --list | sed 's/^/      /'
done
HOME=$home /usr/bin/python3 -I "$repo/drivers/cli/main.py" --stop "$sid" | sed 's/^/    /'
echo "== (d) a run started from the host as run.sh starts one today (argv, cwd and env the host's)"
mkdir -p /home/node/lab020-cwd && cd /home/node/lab020-cwd
HOME=$home /usr/bin/python3 -I "$here/start_from_host.py" "$repo" abcdef 2>&1
cd / && rmdir /home/node/lab020-cwd
mkdir -p $lab/cwd && cd $lab/cwd   # a directory the container has (under the same-path /tmp)
HOME=$home /usr/bin/python3 -I "$here/start_from_host.py" "$repo" abcde0 2>&1
cd /
echo "== the daemon's log"; docker logs $c 2>&1 | sed 's/^/    /'
docker rm -f $c >/dev/null
