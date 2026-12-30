**Feasibility:** no assumptions

# Experiments: what Compose does by itself

Run 2026-12-30 on Docker Engine 29.10.2 with Compose 5.8.1, overlay2, inside this sandbox (nested, no systemd), with `busybox` as every image. Scripts and output are verbatim, each script's last run. Earlier runs failed on faults of the scripts themselves (a registry flag, a container's name, a boot stand-in that left processes behind) and were corrected; what of that says something about Compose is named below.

Two faults of Compose 5.8.1 met on the way: `publish` refuses a short-form port with variables (`'services[web].ports[0]' expected a map or struct, got "string"`), and a `pre_start` step fails on its service's short-form volume (`invalid mount path: 'v:/v' mount path must be absolute`). The long form of each works.

<a id="e1"></a>
## E1: a compose file from a registry

**Shows:** `-f oci://…` asks a question and stops without a terminal, unless `-y`. A local file that `include`s the same artifact asks nothing, merges an override and takes the host's variables, and the same command brings a new version under the same tag: only the changed container is made anew. Without the registry the command fails. (`error: no such object: e1-a-1` is the script's: the project is called `host` there, after the directory, as the included file's `name` does not count. The last line is a `down` without a project.)

```bash
#!/bin/bash
# E1: a compose file from a registry, with what is the host's beside it
d=$(mktemp -d); cd "$d"; export HOME=$d XDG_CACHE_HOME=$d/cache; P=5123
docker run -d --rm --name e1-reg -p 127.0.0.1:$P:5000 registry:2 >/dev/null; sleep 2
mkdir pub host
cat > pub/compose.yml <<Y
name: e1
services:
  a:
    image: busybox
    user: "\${CS_UID:?set by the host}"
    command: sh -c 'cat /k; sleep 1000'
    init: true
    volumes: [{type: bind, source: /etc/hostname, target: /k, read_only: true, bind: {create_host_path: false}}]
  b: {image: busybox, init: true, command: sleep 1000}
Y
R=localhost:$P/stack
pub() { (cd pub && CS_UID=1 docker compose -f compose.yml publish --insecure-registry -y $R:main 2>&1 | tail -2); }
echo "== publish with a bind mount, without -y, no terminal"; (cd pub && CS_UID=1 docker compose --insecure-registry localhost:5123 publish $R:main </dev/null 2>&1 | tail -4)
echo "== publish --insecure-registry -y"; pub
echo "== up from oci://, no terminal, no -y"; CS_UID=1234 docker compose --insecure-registry localhost:5123 -f oci://$R:main up -d </dev/null 2>&1 | tail -12
echo "== the same with -y"; CS_UID=1234 docker compose --insecure-registry localhost:5123 -f oci://$R:main up -d -y </dev/null 2>&1 | tail -6
docker compose -p e1 down -t 0 2>&1 | tail -1
cat > host/compose.yml <<Y
include:
  - path: ["oci://$R:main", /$d/host/override.yml]
    env_file: $d/host/host.env
Y
cat > host/override.yml <<Y
services:
  b: {ports: ["127.0.0.1:18099:80"]}
Y
echo CS_UID=4321 > host/host.env
echo "== a local file that includes the remote one, an override and the host's variables: up -d, no terminal, no -y"
docker compose --insecure-registry localhost:5123 -f host/compose.yml up -d </dev/null 2>&1 | tail -8
show() { docker ps -a --filter label=com.docker.compose.project=${1:-e1} --format '{{.Names}} {{.ID}} {{.Ports}}'; docker inspect ${1:-e1}-a-1 --format 'a user={{.Config.User}}' 2>&1; }
docker compose ls -a; pr=$(docker compose -f host/compose.yml config 2>/dev/null | sed -n 's/^name: //p'); echo "project: $pr"; show $pr
echo "== a new version under the same tag (b's command another), then the same command"
sed -i 's/sleep 1000}/sleep 2000}/' pub/compose.yml; pub
docker compose --insecure-registry localhost:5123 -f host/compose.yml up -d </dev/null 2>&1 | tail -6; show $pr
echo "== the registry gone, the same command"; docker stop -t0 e1-reg >/dev/null
docker compose --insecure-registry localhost:5123 -f host/compose.yml up -d </dev/null 2>&1 | tail -3; echo "exit ${PIPESTATUS[0]}"
docker compose -p $pr down -t 0 2>&1 | tail -1
```

Output:

```text
== publish with a bind mount, without -y, no terminal
only the bind mount declarations will be added to the OCI artifact (not content)
please double check that you are not mounting potential user's sensitive directories or data
a/etc/hostname:/k:ro
Are you ok to publish these bind mount declarations?== publish --insecure-registry -y
 localhost:5123/stack:main publishing 
 localhost:5123/stack:main published 
== up from oci://, no terminal, no -y
Your compose stack "oci://localhost:5123/stack:main" is stored in "/tmp/tmp.gtkt4HDrXU/cache/docker-compose/oci/c6dcdf5e62181cf0b46892a3c2314147c27e9593be7d5d3b8200c91d12ee6235"

Found the following variables in configuration:
VARIABLE   VALUE   SOURCE        REQUIRED   DEFAULT
CS_UID     1234    environment   yes        

Do you want to proceed with these variables?operation cancelled by user
== the same with -y
 Container e1-b-1 Created 
 Container e1-a-1 Created 
 Container e1-b-1 Starting 
 Container e1-a-1 Starting 
 Container e1-b-1 Started 
 Container e1-a-1 Started 
 Network e1_default Removed 
== a local file that includes the remote one, an override and the host's variables: up -d, no terminal, no -y
 Container host-b-1 Creating 
 Container host-a-1 Creating 
 Container host-b-1 Created 
 Container host-a-1 Created 
 Container host-b-1 Starting 
 Container host-a-1 Starting 
 Container host-b-1 Started 
 Container host-a-1 Started 
NAME                STATUS              CONFIG FILES
host                running(2)          /tmp/tmp.gtkt4HDrXU/host/compose.yml
project: 

error: no such object: e1-a-1
== a new version under the same tag (b's command another), then the same command
 localhost:5123/stack:main publishing 
 localhost:5123/stack:main published 
 Container host-a-1 Running 
 Container host-b-1 Recreate 
 Container host-b-1 Recreated 
 Container host-b-1 Starting 
 Container host-b-1 Started 

error: no such object: e1-a-1
== the registry gone, the same command
time="2026-12-30T10:24:27Z" level=info msg="fetch failed" error="failed to do request: Head \"http://localhost:5123/v2/stack/manifests/main\": dial tcp [::1]:5123: connect: connection refused" host="localhost:5123" method=HEAD spanID=c11630d4eee046bb traceID=73b08cd3ec96ec4f97f1d0d22a83f446 url="http://localhost:5123/v2/stack/manifests/main"
failed to pull OCI resource "localhost:5123/stack:main": failed to do request: Head "http://localhost:5123/v2/stack/manifests/main": dial tcp [::1]:5123: connect: connection refused
exit 1
unknown shorthand flag: 't' in -t
```

<a id="e1b"></a>
## E1b: name, profiles, snapshot, cache, digest

**Shows:** The local file gives the name; `.env` and the override beside it are found from any directory. The stack comes back from a snapshot (`config`), **whole only where the profiles are named again**, since the snapshot keeps them; the next usual command then makes no container anew. **Whoever can write Compose's cache decides what runs**: the changed file was used, as root and privileged. By digest it works without the registry.

```bash
#!/bin/bash
# E1b: name, profiles, a left-out service, the cache, a digest, and a snapshot to come back from
d=$(mktemp -d); cd "$d"; export HOME=$d XDG_CACHE_HOME=$d/cache; mkdir pub host
docker run -d --rm --name e1b-reg -p 127.0.0.1:5124:5000 registry:2 >/dev/null; sleep 2; R=localhost:5124/stack
cat > pub/compose.yml <<'Y'
name: remote
services:
  a: {image: busybox, init: true, command: sleep 1000, user: "${CS_UID}"}
  web: {image: busybox, init: true, command: sleep 1000, profiles: [web], ports: [{host_ip: "${WEB_ADDRESS:-127.0.0.1}", published: "${WEB_PORT:-18787}", target: 80}]}
  sweep: {image: busybox, init: true, command: sleep 1000}
Y
(cd pub && docker compose publish --insecure-registry -y $R:main 2>&1 | tail -1)
printf 'name: e1b\ninclude:\n  - path: ["oci://%s:main", ./override.yml]\n' $R > host/compose.yml
echo 'services: {sweep: !reset null}' > host/override.yml
printf 'CS_UID=4321\nCOMPOSE_PROFILES=web\nWEB_PORT=18788\n' > host/.env
C="docker compose --insecure-registry localhost:5124 -f $d/host/compose.yml"
cd /; $C up -d </dev/null 2>&1 | grep -iE 'error|started|failed'
echo "== relative override and .env beside the file, called from /"; docker ps --filter label=com.docker.compose.project=e1b --format '{{.Names}} {{.Ports}}'; docker inspect -f 'user {{.Config.User}}' e1b-a-1
echo "== a snapshot of the whole (config), the containers removed, up from the snapshot, then the usual command"
$C config > $d/snap.yml 2>/dev/null; ids() { docker ps -a --no-trunc --filter label=com.docker.compose.project=e1b --format '{{.Names}} {{.ID}}' | sort; }
$C rm -sf >/dev/null 2>&1; docker compose -p e1b -f $d/snap.yml up -d 2>&1 | grep -iE 'error|started'
echo "-- the same with the profiles named"; $C rm -sf >/dev/null 2>&1; COMPOSE_PROFILES=web docker compose -p e1b -f $d/snap.yml up -d 2>&1 | grep -iE 'error|started'
ids >$d/1; $C up -d >/dev/null 2>&1 </dev/null; ids >$d/2; cmp $d/1 $d/2 && echo "the usual command made none of the $(wc -l <$d/2) anew"
echo "== the cached file changed by somebody who can write the cache; the artifact is the same"
f=$(find $d/cache -name compose.yaml); [ -f "$f" ] || { echo "no cache"; docker rm -f e1b-reg; exit 1; }; ls -l $f | cut -c1-10; sed -i 's/command: sleep 1000, user: "${CS_UID}"/command: sleep 1000, user: "0", privileged: true/' $f
$C up -d </dev/null 2>&1 | grep -E 'a-1 Recreated|rror'; docker inspect -f 'user {{.Config.User}} privileged {{.HostConfig.Privileged}}' e1b-a-1
echo "== by its digest, with the registry gone"
dg=$(basename $(dirname $f)); sed -i "s/stack:main/stack@sha256:$dg/" $d/host/compose.yml; docker stop -t0 e1b-reg >/dev/null; $C up -d </dev/null 2>&1 | tail -1; $C ps -q | wc -l
docker compose -p e1b down -t 0 2>&1 | tail -1
```

Output:

```text
 localhost:5124/stack:main published 
 Container e1b-web-1 Started 
 Container e1b-a-1 Started 
== relative override and .env beside the file, called from /
e1b-web-1 127.0.0.1:18788->80/tcp
e1b-a-1 
user 4321
== a snapshot of the whole (config), the containers removed, up from the snapshot, then the usual command
 Container e1b-a-1 Started 
-- the same with the profiles named
 Container e1b-web-1 Started 
 Container e1b-a-1 Started 
the usual command made none of the 2 anew
== the cached file changed by somebody who can write the cache; the artifact is the same
-rw-------
 Container e1b-a-1 Recreated 
user 0 privileged true
== by its digest, with the registry gone
 Container e1b-web-1 Running 
2
 Network e1b_default Removed
```

<a id="e8"></a>
## E8: a release that needs a newer host part

**Shows:** A required variable stops the update before anything is touched.

```bash
#!/bin/bash
# E8: a release that needs a newer host part says so before it touches anything: a required variable, in a file from a registry
d=$(mktemp -d); cd "$d"; export HOME=$d XDG_CACHE_HOME=$d/cache; mkdir pub host
docker run -d --rm -v /var/lib/registry --name e8-reg -p 127.0.0.1:5125:5000 registry:2 >/dev/null; sleep 2; R=localhost:5125/stack
w() { cat > pub/compose.yml <<Y
name: remote
x-needs: "\${HOST_PART_$1:?this release needs a newer host part: run sudo ./install-host.sh of the new archive}"
services: {a: {image: busybox, init: true, command: sleep $2}}
Y
(cd pub; HOST_PART_1=1 HOST_PART_2=1 docker compose publish --insecure-registry -y $R:main 2>&1 | tail -1); }
printf 'name: e8\ninclude:\n  - path: ["oci://%s:main"]\n' $R > host/compose.yml; echo HOST_PART_1=1 > host/.env
C="docker compose --insecure-registry localhost:5125 -f $d/host/compose.yml"; s() { docker ps -a --filter label=com.docker.compose.project=e8 --format '   {{.Names}} {{.Command}} {{.Status}}'; }
w 1 1000; $C up -d >/dev/null 2>&1 </dev/null; s
w 2 2000; $C up -d </dev/null 2>&1 | tail -2; echo "   exit ${PIPESTATUS[0]}"; s
echo "== the host part renewed"; echo HOST_PART_2=1 >> host/.env; $C up -d </dev/null >/dev/null 2>&1; echo "   exit $?"; s
docker compose -p e8 down -t 0 2>&1 | tail -1; docker stop -t0 e8-reg >/dev/null
```

Output:

```text
 localhost:5125/stack:main published 
e8-a-1 "sleep 1000" Up Less than a second
 localhost:5125/stack:main published 
error while interpolating x-needs: required variable HOST_PART_2 is missing a value: this release needs a newer host part: run sudo ./install-host.sh of the new archive
   exit 1
e8-a-1 "sleep 1000" Up Less than a second
== the host part renewed
   exit 0
e8-a-1 "sleep 2000" Up Less than a second
 Network e8_default Removed
```

<a id="e7"></a>
## E7: an update that fails

**Shows:** An image that cannot be fetched leaves the old containers running. **A preparing container that fails does not**: the others are replaced already and stay `Created`. (The last case failed on the script's YAML, not on the variable; E8 is its repair.)

```bash
#!/bin/bash
# E7: an update that is refused or cannot be fetched: does what ran before go on?
d=$(mktemp -d); cd "$d"
w() { cat > compose.yml <<Y
name: e7
services:
  prepare: {image: busybox, command: "sh -c 'exit $1'"}
  a: {image: $3, init: true, command: sleep $2, depends_on: {prepare: {condition: service_completed_successfully}}}
  b: {image: busybox, init: true, command: sleep $2, depends_on: [a]}
Y
}
s() { docker ps -a --filter label=com.docker.compose.project=e7 --format '   {{.Names}} {{.Command}} {{.Status}}' | sort; }
w 0 1000 busybox; docker compose up -d >/dev/null 2>&1; s
echo "== an image that cannot be fetched"; w 0 2000 busybox@sha256:1111111111111111111111111111111111111111111111111111111111111111; docker compose up -d 2>&1 | tail -1; s
echo "== the new version's prepare fails"; w 1 2000 busybox; docker compose up -d 2>&1 | tail -2; echo "   exit ${PIPESTATUS[0]}"; s
echo "== prepare run first, by itself, then up"; w 0 1000 busybox; docker compose up -d >/dev/null 2>&1; w 1 2000 busybox; docker compose run --rm prepare 2>/dev/null && docker compose up -d; echo "   exit $?"; s
echo "== a variable that is required and missing"; w 0 '${NEEDS_HOST_2:?run install-host.sh again}' busybox; docker compose up -d 2>&1 | tail -1; s
docker compose -p e7 down -t 0 2>&1 | tail -1
```

Output:

```text
e7-a-1 "sleep 1000" Up Less than a second
e7-b-1 "sleep 1000" Up Less than a second
e7-prepare-1 "sh -c 'exit 0'" Exited (0) 1 second ago
== an image that cannot be fetched
Error response from daemon: manifest for busybox@sha256:1111111111111111111111111111111111111111111111111111111111111111 not found: manifest unknown: manifest unknown
e7-a-1 "sleep 1000" Up 2 seconds
e7-b-1 "sleep 1000" Up 1 second
e7-prepare-1 "sh -c 'exit 0'" Exited (0) 2 seconds ago
== the new version's prepare fails
 Container e7-a-1 not started: condition "service_completed_successfully" of service "prepare" not met 
service "prepare" didn't complete successfully: exit 1
   exit 1
e7-a-1 "sleep 2000" Created
e7-b-1 "sleep 2000" Created
e7-prepare-1 "sh -c 'exit 1'" Exited (1) Less than a second ago
== prepare run first, by itself, then up
   exit 1
e7-a-1 "sleep 1000" Up 1 second
e7-b-1 "sleep 1000" Up Less than a second
e7-prepare-1 "sh -c 'exit 0'" Exited (0) 1 second ago
== a variable that is required and missing
yaml: line 4: did not find expected ',' or '}'
e7-a-1 "sleep 1000" Up 1 second
e7-b-1 "sleep 1000" Up 1 second
e7-prepare-1 "sh -c 'exit 0'" Exited (0) 1 second ago
 Network e7_default Removed
```

<a id="e3"></a>
## E3: what Compose notices

**Shows:** Not a changed file behind a bind mount, a secret or a config; yes a changed image behind the same tag.

```bash
#!/bin/bash
# E3: which changes Compose sees by itself; and its pre_start, secrets and configs
d=$(mktemp -d); cd "$d"; echo one >f; echo one >s; echo one >c
cat > compose.yml <<'Y'
name: e3
services:
  bind: {image: busybox, init: true, command: sleep 1000, volumes: ["./f:/f:ro"]}
  secret: {image: busybox, init: true, command: sleep 1000, secrets: [s]}
  config: {image: busybox, init: true, command: sleep 1000, configs: [c]}
  inline: {image: busybox, init: true, user: "1234:1234", command: "sh -c 'id; sleep 1000'", configs: [{source: i, target: /etc/passwd}]}
secrets: {s: {file: ./s}}
configs: {c: {file: ./c}, i: {content: "root:x:0:0::/:/bin/false\nsandbox:x:1234:1234::/home:${SH:-/bin/sh}\n"}}
Y
ids() { docker ps -a --filter label=com.docker.compose.project=e3 --format '{{.Names}} {{.ID}}' | sort; }
docker compose up -d 2>&1 | grep -i error; sleep 1; echo "inline: $(docker logs e3-inline-1 2>&1)"; docker ps -a --filter label=com.docker.compose.project=e3 --format "{{.Names}} {{.Status}}"; ids >1
again() { docker compose up -d 2>&1 | grep -i -E 'error|warn'; ids >2; echo "made anew: $(diff 1 2 | sed -n 's/^> \(\S*\) .*/\1/p' | tr '\n' ' ')"; cp 2 1; }
echo "== nothing changed"; again
echo "== the files' contents changed"; echo two >f; echo two >s; echo two >c; again
echo "== the inline config changed"; SH=/bin/ash again
echo "== the tag busybox leads to another image"; 
docker tag busybox e3img; sed -i 's/bind: {image: busybox/bind: {image: "e3img", pull_policy: never/' compose.yml; SH=/bin/ash again
echo FROM busybox | docker build -q --label x=y -t e3img - >/dev/null; SH=/bin/ash again
docker compose down -t 0 -v 2>&1 | tail -1; docker rmi e3img >/dev/null
```

Output:

```text
inline: uid=1234(sandbox) gid=1234 groups=1234
e3-inline-1 Up 1 second
e3-secret-1 Up 2 seconds
e3-config-1 Up 1 second
e3-bind-1 Up 2 seconds
== nothing changed
made anew: 
== the files' contents changed
made anew: 
== the inline config changed
made anew: 
== the tag busybox leads to another image
made anew: e3-bind-1 
made anew: e3-bind-1 
 Network e3_default Removed
```

<a id="e3b"></a>
## E3b: an inline config with other content

**Shows:** Not noticed either. An inline config also cannot be put into a container with a read-only root (`cannot create config … in read-only service`, met in an earlier run of E3).

```bash
#!/bin/bash
# E3b: an inline config's content another, seen by Compose?
d=$(mktemp -d); cd "$d"
w() { printf 'name: e3b\nservices:\n  i: {image: busybox, init: true, command: sleep 1000, configs: [{source: c, target: /c}]}\nconfigs: {c: {content: "%s"}}\n' "$1" >compose.yml; }
w one; docker compose up -d >/dev/null 2>&1; a=$(docker ps -q -f name=e3b-i-1); w two; docker compose config | grep content
docker compose up -d >/dev/null 2>&1; b=$(docker ps -q -f name=e3b-i-1); [ "$a" = "$b" ] && echo "same container, which has: $(docker exec e3b-i-1 cat /c)" || echo "another container, which has: $(docker exec e3b-i-1 cat /c)"
docker inspect e3b-i-1 --format '{{json .Config.Labels}}' | tr ',' '\n' | grep -i hash
docker compose down -t 0 2>/dev/null
```

Output:

```text
    content: two
same container, which has: one
{"com.docker.compose.config-hash":"3e29176af8ce5b6e9f5657b36ed49344d7fd66a9dff361c851261969e9f72374"
```

<a id="e5"></a>
## E5: `pre_start`

**Shows:** Root's step before a service that is not root's; it runs again when the container is made anew, and at no restart.

```bash
#!/bin/bash
# E5: Compose's pre_start, root's step before a service that is not root's
d=$(mktemp -d); cd "$d"
cat > compose.yml <<'Y'
name: e5
services:
  hook:
    image: busybox
    init: true
    user: "1234:1234"
    command: sh -c 'cat /v/made; sleep ${T:-1000}'
    volumes: [{type: volume, source: v, target: /v}]
    pre_start: [{user: "0", command: "sh -c 'date +%s >>/v/made'"}]
volumes: {v: }
Y
n() { echo "$1: steps run so far: $(docker run --rm -v e5_v:/v busybox wc -l </dev/null /v/made | cut -d' ' -f1)"; }
docker compose up -d 2>&1 | grep -iE 'error|warn'; n "first up"
docker compose up -d 2>&1 | grep -iE 'error|warn'; n "up again"
T=2000 docker compose up -d 2>&1 | grep -iE 'error|warn'; n "definition changed"
docker compose restart -t 0 >/dev/null 2>&1; n "restart"
docker compose down -t 0 -v 2>&1 | tail -1
```

Output:

```text
first up: steps run so far: 1
up again: steps run so far: 1
definition changed: steps run so far: 2
restart: steps run so far: 2
 Network e5_default Removed
```
