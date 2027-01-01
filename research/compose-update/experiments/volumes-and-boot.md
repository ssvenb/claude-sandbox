**Feasibility:** no assumptions

# Experiments: volumes, a boot, a broker in a container

Run 2026-12-30 on Docker Engine 29.10.2 with Compose 5.8.1, overlay2, inside this sandbox (nested, no systemd), with `busybox` as every image. Scripts and output are verbatim, each script's last run. Earlier runs failed on faults of the scripts themselves (a registry flag, a container's name, a boot stand-in that left processes behind) and were corrected; what of that says something about Compose is named below.

E4 and E6 use a Docker daemon of their own in a container (`docker:29-dind`); E4's "boot" is that container killed and started, with `/run` a fresh tmpfs. No systemd took part.

<a id="e2"></a>
## E2: a preparing container, and parts of a volume mounted

**Shows:** Keys and an `/etc/passwd` as single files of a volume, read-only; directories as subpaths. The preparing container runs at each `up`, the others stay. A link that leads **out of** the volume is refused. An `external` volume survives `down -v`. `--wait` ends with 0.

```bash
#!/bin/bash
# E2: a one-shot container of root's that fills a volume, and mounts of parts of volumes in place of the staged ones
d=$(mktemp -d); cd "$d"; docker volume create e2state >/dev/null
cat > compose.yml <<'Y'
name: e2
x-c: &c {image: busybox, init: true, user: "1234:1234", read_only: true, cap_drop: [ALL], security_opt: ["no-new-privileges:true"], depends_on: {prepare: {condition: service_completed_successfully}}}
services:
  prepare:
    image: busybox
    network_mode: none
    cap_drop: [ALL]
    cap_add: [CHOWN, DAC_OVERRIDE]
    read_only: true
    command: ["sh", "-c", "umask 077; [ -s /keys/service.key ] || head -c32 /dev/urandom | base64 >/keys/service.key; printf 'root:x:0:0::/:/bin/false\nsandbox:x:1234:1234::/home/sandbox:/bin/sh\n' >/keys/passwd; chmod 400 /keys/*; chown 1234 /keys/*; mkdir -p /state/agent /state/poll; chown 1234:1234 /state/agent /state/poll; echo prepared"]
    volumes: ["keys:/keys", "state:/state"]
  agent:
    <<: *c
    command: ["sh", "-c", "id; md5sum /k; ls /home; touch /home/x && echo state writable; (echo x >/k) 2>&1; sleep 1000"]
    volumes:
      - {type: volume, source: keys, target: /k, read_only: true, volume: {subpath: service.key, nocopy: true}}
      - {type: volume, source: keys, target: /etc/passwd, read_only: true, volume: {subpath: passwd, nocopy: true}}
      - {type: volume, source: state, target: /home, volume: {subpath: agent, nocopy: true}}
  poll: {<<: *c, command: "sleep ${POLL:-1000}"}
volumes: {keys: {name: e2keys}, state: {name: e2state, external: true}}
Y
ids() { docker ps -a --filter label=com.docker.compose.project=e2 --format '{{.Names}} {{.ID}} {{.Status}}' | sort; }
echo "== up"; docker compose up -d 2>&1 | tail -8; sleep 1; docker logs e2-agent-1; ids
echo "== up again, nothing changed"; docker compose up -d 2>&1 | tail -5; ids; echo "prepare ran $(docker logs e2-prepare-1 2>&1 | grep -c prepared) times"
echo "== one service's command changed"; POLL=2000 docker compose up -d 2>&1 | tail -5; ids
echo "== up --wait with the one-shot container in the project"; POLL=2000 docker compose up -d --wait >/dev/null 2>&1; echo "exit $?"
echo "== the key's content changed: is agent made anew?"
docker run --rm -v e2keys:/keys busybox sh -c 'echo other >/keys/new; chown 1234 /keys/new; mv /keys/new /keys/service.key'
b=$(docker ps -q -f name=e2-agent-1); POLL=2000 docker compose up -d >/dev/null 2>&1; [ "$b" = "$(docker ps -q -f name=e2-agent-1)" ] && echo "no, same container; it sees: $(docker exec e2-agent-1 md5sum /k), the volume has $(docker run --rm -v e2keys:/k busybox md5sum /k/service.key)"
echo "== a link in place of the directory (absolute, and by ..), as a container could leave it"
for l in /etc ../../../../../../../../etc; do
docker run --rm -v e2state:/s busybox sh -c "rm -rf /s/agent; ln -s $l /s/agent"
docker compose up -d --force-recreate --no-deps agent 2>&1 | tail -2; done
echo "== down -v"; docker compose down -t 0 -v 2>&1 | tail -4; docker volume ls -q | grep e2; docker volume rm e2state e2keys 2>/dev/null
```

Output:

```text
== up
 Container e2-prepare-1 Starting 
 Container e2-prepare-1 Started 
 Container e2-prepare-1 Waiting 
 Container e2-prepare-1 Exited 
 Container e2-poll-1 Starting 
 Container e2-agent-1 Starting 
 Container e2-poll-1 Started 
 Container e2-agent-1 Started 
uid=1234(sandbox) gid=1234 groups=1234
14fcdfdd7b5ced0ac673affa91dfc114  /k
state writable
sh: line 0: can't create /k: Read-only file system
e2-agent-1 93242f18a53e Up 1 second
e2-poll-1 395631a7a119 Up 2 seconds
e2-prepare-1 4a36c00372bd Exited (0) 2 seconds ago
== up again, nothing changed
 Container e2-poll-1 Running 
 Container e2-prepare-1 Starting 
 Container e2-prepare-1 Started 
 Container e2-prepare-1 Waiting 
 Container e2-prepare-1 Exited 
e2-agent-1 93242f18a53e Up 2 seconds
e2-poll-1 395631a7a119 Up 2 seconds
e2-prepare-1 4a36c00372bd Exited (0) Less than a second ago
prepare ran 2 times
== one service's command changed
 Container e2-prepare-1 Started 
 Container e2-prepare-1 Waiting 
 Container e2-prepare-1 Exited 
 Container e2-poll-1 Starting 
 Container e2-poll-1 Started 
e2-agent-1 93242f18a53e Up 3 seconds
e2-poll-1 edde08b2e38a Up Less than a second
e2-prepare-1 4a36c00372bd Exited (0) Less than a second ago
== up --wait with the one-shot container in the project
exit 0
== the key's content changed: is agent made anew?
no, same container; it sees: 14fcdfdd7b5ced0ac673affa91dfc114  /k, the volume has ba7790b1708b71cb2b61b1a30d824712  /k/service.key
== a link in place of the directory (absolute, and by ..), as a container could leave it
 Container e2-agent-1 Error response from daemon: path concatenation escapes the base directory, base: /var/lib/docker/volumes/e2state/_data, subpath: agent 
Error response from daemon: path concatenation escapes the base directory, base: /var/lib/docker/volumes/e2state/_data, subpath: agent
 Container e2-agent-1 Error response from daemon: path concatenation escapes the base directory, base: /var/lib/docker/volumes/e2state/_data, subpath: agent 
Error response from daemon: path concatenation escapes the base directory, base: /var/lib/docker/volumes/e2state/_data, subpath: agent
== down -v
 Network e2_default Removing 
 Volume e2keys Removing 
 Volume e2keys Removed 
 Network e2_default Removed 
e2state
e2state
```

<a id="e2b"></a>
## E2b: a link that stays inside the volume

**Shows:** **It is followed**: a place that a container can write to can lead to another place of the volume. (`f` is the file in `credentials`.)

```bash
#!/bin/bash
# E2b: a link that stays inside the volume, and a missing place
docker volume create e2b >/dev/null
docker run --rm -v e2b:/s busybox sh -c 'mkdir -p /s/credentials /s/runs/r1; echo secret >/s/credentials/f; ln -s ../../credentials /s/runs/r1/files; ln -s /credentials /s/runs/r1/abs'
for p in runs/r1/files runs/r1/abs runs/none; do echo "-- $p"; docker run --rm --mount type=volume,src=e2b,dst=/m,volume-subpath=$p busybox ls /m 2>&1 | head -2; done
docker volume rm e2b
```

Output:

```text
-- runs/r1/files
f
-- runs/r1/abs
docker: Error response from daemon: cannot access path /var/lib/docker/volumes/e2b/_data/runs/r1/abs: lstat /credentials: no such file or directory

-- runs/none
docker: Error response from daemon: cannot access path /var/lib/docker/volumes/e2b/_data/runs/none: lstat /var/lib/docker/volumes/e2b/_data/runs/none: no such file or directory

e2b
```

<a id="e9"></a>
## E9: a mount that lies inside another container's

**Shows:** where the agent service can write, it can lead the sandbox service's mount to the credentials, from its next start on. With the home copies beside `agent/` it cannot. (Run after the review of 2026-12-30; an earlier run of the second half used the tree that the first had changed, and was corrected.)

```bash
#!/bin/bash
# E9: a place that lies inside another container's: replaced by a link, and the same with both side by side
docker volume create e9 >/dev/null
v() { docker run --rm -v e9:/s busybox sh -c "$1"; }
v 'mkdir -p /s/state/agent/homes /s/state/credentials /s/state/homes; echo signing-key >/s/state/credentials/key; echo copy >/s/state/agent/homes/copy; echo copy >/s/state/homes/copy; chown -R 1234 /s/state/agent /s/state/homes /s/state/credentials'
c() { docker run "$@"; }
M=type=volume,src=e9
echo "== today's places: homes inside agent/, which the agent service can write to"
c -d --name e9-sandbox --user 1234 --init --mount $M,dst=/homes,volume-subpath=state/agent/homes busybox sleep 1000 >/dev/null
c --rm --user 1234 --cap-drop ALL --mount $M,dst=/agent,volume-subpath=state/agent busybox sh -c 'mv /agent/homes /agent/away && ln -s ../credentials /agent/homes && echo "agent: replaced it"'
echo "sandbox, still running, sees: $(docker exec e9-sandbox ls /homes)"
docker restart -t 0 e9-sandbox >/dev/null; echo "sandbox, restarted, sees: $(docker exec e9-sandbox ls /homes)"
docker exec e9-sandbox sh -c 'echo x >>/homes/key && echo "sandbox: can write to it"'
docker rm -f e9-sandbox >/dev/null; docker volume rm e9 >/dev/null; docker volume create e9 >/dev/null
v 'mkdir -p /s/state/agent /s/state/credentials /s/state/homes; echo signing-key >/s/state/credentials/key; echo copy >/s/state/homes/copy; chown -R 1234 /s/state/agent /s/state/homes /s/state/credentials'
echo "== afresh, homes beside agent/ in the volume, mounted at the same path in the agent's container"
c --rm --user 1234 --cap-drop ALL --mount $M,dst=/agent,volume-subpath=state/agent --mount $M,dst=/agent/homes,volume-subpath=state/homes busybox sh -c 'echo "agent sees: $(ls /agent/homes)"; mv /agent/homes /agent/away 2>&1; rmdir /agent/homes 2>&1; true'
c --rm --user 1234 --cap-drop ALL --mount $M,dst=/agent,volume-subpath=state/agent busybox sh -c 'rm -rf /agent/homes; ln -s ../credentials /agent/homes; echo "agent, without that mount: put a link at the empty mount point"'
echo "sandbox, started anew, sees: $(c --rm --user 1234 --mount $M,dst=/homes,volume-subpath=state/homes busybox ls /homes)"
docker volume rm e9 >/dev/null
```

Output:

```text
== today's places: homes inside agent/, which the agent service can write to
agent: replaced it
sandbox, still running, sees: copy
sandbox, restarted, sees: key
sandbox: can write to it
== afresh, homes beside agent/ in the volume, mounted at the same path in the agent's container
agent sees: copy
mv: can't rename '/agent/homes': Device or resource busy
rmdir: '/agent/homes': Device or resource busy
agent, without that mount: put a link at the empty mount point
sandbox, started anew, sees: copy
```

<a id="e4"></a>
## E4: a boot without a unit of ours

**Shows:** What is mounted from disk comes up by itself. What is mounted from `/run` does not, nor what is published at an address that is not there, and **Docker does not try again** when they return. All start at once; `depends_on` does not count. A container whose extra network is gone makes a plain `up` fail.

```bash
#!/bin/bash
# E4: a restart of the daemon with /run emptied, as at a boot; no unit of ours. In a daemon of its own.
docker rm -f e4 >/dev/null 2>&1; docker run -d --name e4 --privileged --tmpfs /run --entrypoint sleep docker:29-dind 100000 >/dev/null
docker save busybox | docker exec -i e4 sh -c 'cat >/bb.tar'
x() { docker exec -i e4 sh -c "$1"; }
start() { docker exec -d e4 sh -c 'dockerd --storage-driver vfs >>/d.log 2>&1'; for i in $(seq 60); do x 'docker info >/dev/null 2>&1' && return; sleep .5; done; echo "no daemon"; x 'tail -5 /d.log'; }
start; x 'docker load -qi /bb.tar; docker version -f "Engine {{.Server.Version}}"; docker compose version; ip addr add 10.99.99.9/32 dev lo; mkdir -p /run/staged /srv/ondisk; echo k >/run/staged/key; echo k >/srv/ondisk/key; mkdir -p /c'
docker exec -i e4 sh -c 'cat >/c/compose.yml' <<'Y'
name: e4
x-c: &c {image: busybox, init: true, command: sh -c 'date +%T.%N; sleep 10000', restart: unless-stopped}
services:
  prepare: {image: busybox, command: sh -c 'date +%T; echo prepared', restart: "no"}
  first: {<<: *c, depends_on: {prepare: {condition: service_completed_successfully}}}
  second: {<<: *c, command: "sh -c 'date +%T.%N; sleep 10000'", depends_on: [first]}
  staged: {<<: *c, volumes: [{type: bind, source: /run/staged/key, target: /k, read_only: true, bind: {create_host_path: false}}]}
  ondisk: {<<: *c, volumes: [{type: bind, source: /srv/ondisk/key, target: /k, read_only: true, bind: {create_host_path: false}}]}
  sockdir: {<<: *c, volumes: [{type: bind, source: /run/made-by-docker, target: /s}]}
  published: {<<: *c, ports: ["10.99.99.9:18080:80"]}
  onrun: {<<: *c}
Y
x 'cd /c; docker compose up -d 2>&1 | grep -iE "error|warn"; docker network create run1 >/dev/null; docker network connect run1 e4-onrun-1; docker ps -a --format "{{.Names}} {{.Status}}" | sort'
sleep 11   # Docker takes a restart policy up once a container ran 10 s
echo "== the daemon killed as by a power cut, /run emptied, the address not there"
docker restart -t 0 e4 >/dev/null; x 'ls /run; rm -f /var/run/docker.pid'
start; sleep 5; echo "-- 5 s after"; x 'docker ps -a --format "{{.Names}} {{.Status}}" | sort; docker inspect -f "{{.Name}} {{.State.Error}}" $(docker ps -aq) | grep -v " $" | cut -c1-230; ls -ld /run/made-by-docker; echo "first: $(docker logs e4-first-1 2>&1 | tail -1)  second: $(docker logs e4-second-1 2>&1 | tail -1); prepare ran $(docker logs e4-prepare-1 2>&1 | grep -c prepared) times"'
echo "== the address and the staged file come back; 25 s"; x 'ip addr add 10.99.99.9/32 dev lo; mkdir -p /run/staged; echo k >/run/staged/key'; sleep 25; x 'docker ps -a --format "{{.Names}} {{.Status}}" | grep -E "publ|stag"'
echo "== docker compose up -d by hand"; x 'cd /c; docker compose up -d 2>&1 | grep -iE "error|warn|started|recreated"; docker ps -a --format "{{.Names}} {{.Status}}" | grep -E "publ|stag"'
echo "== a container of the stack that was down as a run's network went"; x 'docker stop -t0 e4-onrun-1 >/dev/null; docker network rm run1; cd /c; docker compose up -d 2>&1 | tail -2; docker ps -a --format "{{.Names}} {{.Status}}" | grep onrun; docker compose up -d --force-recreate onrun 2>&1 | tail -1; docker ps -a --format "{{.Names}} {{.Status}}" | grep onrun'
docker rm -f e4 >/dev/null
```

Output:

```text
Loaded image: busybox:latest
Engine 29.10.2
Docker Compose version v5.8.1
e4-first-1 Up 1 second
e4-ondisk-1 Up 1 second
e4-onrun-1 Up 3 seconds
e4-prepare-1 Exited (0) 3 seconds ago
e4-published-1 Up 2 seconds
e4-second-1 Up Less than a second
e4-sockdir-1 Up 2 seconds
e4-staged-1 Up 4 seconds
== the daemon killed as by a power cut, /run emptied, the address not there
-- 5 s after
e4-first-1 Up 6 seconds
e4-ondisk-1 Up 6 seconds
e4-onrun-1 Up 6 seconds
e4-prepare-1 Exited (0) 21 seconds ago
e4-published-1 Exited (255) 6 seconds ago
e4-second-1 Up 6 seconds
e4-sockdir-1 Up 6 seconds
e4-staged-1 Exited (255) 6 seconds ago
/e4-staged-1 no such file or directory
/e4-published-1 failed to set up container networking: driver failed programming external connectivity on endpoint e4-published-1 (3f6e05ca6e7821dd373e701a358281f9291564a762a77b2e21d1ba30e9c5261b): failed to bind host port 10.99.9
drwxr-xr-x    2 root     root            40 Dec 30 10:23 /run/made-by-docker
first: 10:23:34.%N  second: 10:23:34.%N; prepare ran 1 times
== the address and the staged file come back; 25 s
e4-staged-1 Exited (255) 31 seconds ago
e4-published-1 Exited (255) 31 seconds ago
== docker compose up -d by hand
 Container e4-staged-1 Started 
 Container e4-published-1 Started 
 Container e4-prepare-1 Started 
e4-staged-1 Up 1 second
e4-published-1 Up 1 second
== a container of the stack that was down as a run's network went
run1
 Container e4-prepare-1 interrupted by the failure of Container e4-onrun-1 
Error response from daemon: failed to set up container networking: network 64abb29dce63dfa7cac1499907b28349494d837bf600b015dcd3c702f6b457bf not found
e4-onrun-1 Exited (143) Less than a second ago
 Container e4-onrun-1 Started 
e4-onrun-1 Up Less than a second
```

<a id="e6"></a>
## E6: a broker in a container

**Shows:** Its own bind mounts reach Docker only with `SYS_ADMIN` and `rshared`. A container with Docker's socket and no capability reads the host's `/etc/shadow`.

```bash
#!/bin/bash
# E6: what a broker in a container needs: a mount that it makes, seen by Docker; the caller's uid on its socket; replacing itself
docker run -d --name e6d --privileged --tmpfs /run --entrypoint sh docker:29-dind -c 'mount --make-rshared /; dockerd --storage-driver vfs >/d.log 2>&1' >/dev/null
docker save busybox | docker exec -i e6d sh -c 'cat >/bb.tar'
x() { docker exec -i e6d sh -c "$1"; }
for i in $(seq 60); do x 'docker info >/dev/null 2>&1' && break; sleep .5; done; x 'docker load -qi /bb.tar'
x 'mkdir -p /srv/a /run/stage; echo hello >/srv/a/f'
try() { echo "-- $1"; x "docker rm -f bb >/dev/null 2>&1; docker run -d --name bb $1 -v /srv:/srv busybox sh -c 'mkdir -p /run/stage/m; mount --bind /srv/a /run/stage/m && echo mounted; sleep 100' >/dev/null; sleep 1; docker logs bb 2>&1; docker run --rm --mount type=bind,src=/run/stage/m,dst=/m busybox ls /m 2>&1 | sed 's/^/another container sees: /'; umount /run/stage/m 2>/dev/null; rm -rf /run/stage/m" ; }
try "-v /run/stage:/run/stage"
try "--cap-add SYS_ADMIN -v /run/stage:/run/stage"
try "--cap-add SYS_ADMIN -v /run/stage:/run/stage:rshared"
try "--cap-add SYS_ADMIN --security-opt apparmor=unconfined -v /run/stage:/run/stage:rshared"
echo "-- a container that has Docker's socket and no capability, to root's files of the host"
x "docker run --rm --cap-drop ALL --read-only -v /var/run/docker.sock:/s -v \$(command -v docker):/d:ro busybox /d -H unix:///s run --rm -v /:/host busybox head -c 20 /host/etc/shadow"
docker rm -f e6d >/dev/null
```

Output:

```text
Loaded image: busybox:latest
-- -v /run/stage:/run/stage
mount: permission denied (are you root?)
-- --cap-add SYS_ADMIN -v /run/stage:/run/stage
mounted
-- --cap-add SYS_ADMIN -v /run/stage:/run/stage:rshared
mounted
another container sees: f
-- --cap-add SYS_ADMIN --security-opt apparmor=unconfined -v /run/stage:/run/stage:rshared
mounted
another container sees: f
-- a container that has Docker's socket and no capability, to root's files of the host
root:*::0:::::
bin:!
```
