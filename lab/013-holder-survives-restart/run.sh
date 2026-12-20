#!/bin/sh
# ASM-13: in one host-side-like container under --init, no systemd, a light supervisor of our own
# runs the REAL sandbox service daemon; a terminal session (holder) and a run's job are started
# through it; the supervisor restarts the daemon by its process group, then (the alternative) by
# its whole process tree. Rebuilds and extends the wiki's E6. Writes results/run.log.
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
lab=/tmp/lab013; home=$lab/home; c=lab013-c
mkdir -p "$here/results"; exec > "$here/results/run.log" 2>&1
echo "date: $(date -u +%FT%TZ)  commit: $(git -C "$repo" rev-parse --short HEAD)  docker: $(docker version -f '{{.Server.Version}}')  kernel: $(uname -r)"
docker rm -f $c >/dev/null 2>&1; rm -rf $lab
# What install.sh leaves for the services (INST-88, SVC-29): the environment file and the service key.
mkdir -p $home/.config/claude-sandbox $home/.local/state/claude-sandbox $lab/logs
chmod 700 $home/.local/state/claude-sandbox
printf 'PATH=/usr/local/bin:/usr/bin:/bin\n' > $home/.config/claude-sandbox/environment
head -c 32 /dev/urandom > $home/.local/state/claude-sandbox/service.key
chmod 600 $home/.config/claude-sandbox/environment $home/.local/state/claude-sandbox/service.key
cp "$here/job.py" $lab/
cat > $lab/programs.json <<JSON
{"programs": {"sandbox": {"argv": ["python3", "-I", "$repo/src/services/sandbox/host/daemon.py"]}}}
JSON
docker build -q -t lab013:img "$here" >/dev/null
docker run -d --name $c --user "$(id -u):$(id -g)" --userns host --network host --init \
  --cap-drop ALL --security-opt no-new-privileges -e HOME=$home -e LAB=$lab \
  -v /tmp:/tmp -v "$repo:$repo:ro" -v "$here:$here:ro" lab013:img \
  python3 -I "$here/supervisor.py" $lab/programs.json $lab/ctl.sock $lab/logs >/dev/null
x() { docker exec -e HOME=$home -e LAB=$lab $c python3 -I "$@"; }
sleep 2
echo "== (1) run A: a terminal session and a run's job, through the real daemon"
x "$here/scenario.py" setup 0a1b2c
echo "== (2) the supervisor restarts the daemon: SIGTERM to its process group only (A')"
x "$here/ctl.py" $lab/ctl.sock restart sandbox group
x "$here/scenario.py" list
x "$here/scenario.py" check 0a1b2c callback
echo "== (3) run B, started by the restarted daemon; then the alternative: the daemon restarted with every"
echo "   process under it, as a control-group kill (systemd without scopes) would"
x "$here/scenario.py" setup 1b2c3d
x "$here/ctl.py" $lab/ctl.sock restart sandbox tree
x "$here/scenario.py" check 1b2c3d
x "$here/scenario.py" check 0a1b2c
echo "== (4) the container itself restarted (docker restart: what an image update's re-creation does too)"
docker restart -t 5 $c >/dev/null; sleep 2
x "$here/scenario.py" list
x "$here/scenario.py" check 0a1b2c
echo "== the supervisor's log"; docker logs $c 2>&1 | sed 's/^/    /'
echo "== the daemon's log (every daemon of the run)"; sed 's/^/    /' $lab/logs/sandbox.log
touch $lab/job.stop; docker rm -f $c >/dev/null
