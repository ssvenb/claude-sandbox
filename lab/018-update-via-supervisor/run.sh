#!/bin/sh
# ASM-18: the web UI's update inside the host-side container, restarting each service program and
# last the web server itself through the supervisor's restart interface (no systemctl); a session
# and a run's job survive it and are taken back. Writes results/run.log.
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
lab=/tmp/lab018; home=$lab/home; c=lab018-c; port=18718
mkdir -p "$here/results"; exec > "$here/results/run.log" 2>&1
echo "date: $(date -u +%FT%TZ)  commit: $(git -C "$repo" rev-parse --short HEAD)  docker: $(docker version -f '{{.Server.Version}}')  kernel: $(uname -r)"
docker rm -f $c >/dev/null 2>&1; rm -rf $lab
mkdir -p $home/.config/claude-sandbox $home/.local/state/claude-sandbox $lab/logs
chmod 700 $home/.local/state/claude-sandbox
printf 'PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin\n' > $home/.config/claude-sandbox/environment
head -c 32 /dev/urandom > $home/.local/state/claude-sandbox/service.key
chmod 600 $home/.config/claude-sandbox/environment $home/.local/state/claude-sandbox/service.key
cp "$here/job.py" $lab/
# The update's checkout: a clone of a local origin one commit behind it (install.sh a stand-in).
g() { git -c user.name=lab -c user.email=lab@lab -c init.defaultBranch=main "$@"; }
g init -q $lab/work && printf '#!/bin/sh\necho "install.sh (stand-in) $*"\n' > $lab/work/install.sh && chmod +x $lab/work/install.sh
g -C $lab/work add . && g -C $lab/work commit -qm one && g clone -q --bare $lab/work $lab/origin.git
g clone -q $lab/origin.git $lab/checkout
echo two > $lab/work/two && g -C $lab/work add . && g -C $lab/work commit -qm two 
g -C $lab/origin.git fetch -q $lab/work main:main  # origin one commit ahead (a fetch into it: no push)
d="$repo/src/services"; vj="\"python3\", \"-I\", \"$repo/src/interfaces/driver/host/views.py\", \"job\""
cat > $lab/programs.json <<JSON
{"programs": {
  "sandbox": {"argv": ["python3", "-I", "$d/sandbox/host/daemon.py"]},
  "credentials": {"argv": ["python3", "-I", "$d/credentials/host/daemon.py"]},
  "plugin-data": {"argv": ["python3", "-I", "$d/plugin_data/host/daemon.py"]},
  "agent": {"argv": ["python3", "-I", "$d/agent/host/daemon.py"]},
  "poll": {"argv": ["python3", "-I", "$d/poll/host/daemon.py", $vj]},
  "credproxy": {"argv": ["python3", "-I", "$d/credproxy/host/daemon.py", $vj]},
  "web": {"argv": ["/opt/venv/bin/python", "-I", "$here/web_real.py", "--port", "$port"],
          "env": {"LAB_CHECKOUT": "$lab/checkout", "LAB_CONTROL": "$lab/ctl.sock", "LAB_REPO": "$repo"}}}}
JSON
# The host image of lab/021 (the locked venv, git): the real web server needs the venv.
img=claude-sandbox-host:lab021
docker image inspect $img >/dev/null 2>&1 || "$here/../021-host-image/run.sh" >/dev/null 2>&1
echo "image: $img $(docker image inspect -f '{{.Id}}' $img | cut -c1-19) $(docker run --rm --entrypoint sh $img -c 'python3 --version; git --version' | tr '\n' ' ')"
docker run -d --name $c --user "$(id -u):$(id -g)" --userns host --network host --init \
  --cap-drop ALL --security-opt no-new-privileges -e HOME=$home -e LAB=$lab \
  -v /tmp:/tmp -v "$repo:$repo:ro" -v "$here:$here:ro" --entrypoint python3 $img \
  -I "$here/supervisor.py" $lab/programs.json $lab/ctl.sock $lab/logs >/dev/null
x() { docker exec -e HOME=$home -e LAB=$lab $c python3 -I "$@"; }
web() { python3 -I -c 'import sys, urllib.request as u; r = u.urlopen(u.Request(sys.argv[1], method=sys.argv[2], data=b"" if sys.argv[2] == "POST" else None), timeout=60); b = r.read().decode(); print("   ", sys.argv[2], sys.argv[1], "->", r.status, b[:400])' "http://127.0.0.1:$port/$1" "$2"; }
for i in $(seq 1 30); do web api/state GET >/dev/null 2>&1 && break; sleep 1; done
echo "== (1) a terminal session and a run's job through the real sandbox daemon; every daemon answers"
x "$here/scenario.py" setup 0a1b2c
x "$here/scenario.py" services
echo "== (2) the programs before the update (supervisor status); the web server, from the host's loopback"
x "$here/ctl.py" $lab/ctl.sock status
web api/state GET
echo "   checkout at: $(git -C $lab/checkout log --oneline -1)"
echo "== (3) the update, asked of the web server from the host: POST /api/server/sync (the real route)"
web api/server/sync POST
sleep 4; for i in $(seq 1 30); do web api/state GET >/dev/null 2>&1 && break; sleep 1; done
echo "== (4) after it"
x "$here/ctl.py" $lab/ctl.sock status
web api/state GET
echo "   checkout at: $(git -C $lab/checkout log --oneline -1)"
x "$here/scenario.py" services
x "$here/scenario.py" check 0a1b2c callback
echo "== the supervisor's log"; docker logs $c 2>&1 | sed 's/^/    /'
echo "== the sandbox daemon's log"; sed 's/^/    /' $lab/logs/sandbox.log
echo "== the web server's log"; sed 's/^/    /' $lab/logs/web.log
touch $lab/job.stop; docker rm -f $c >/dev/null
