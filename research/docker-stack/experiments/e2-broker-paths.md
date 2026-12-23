**Feasibility:** no assumptions

# E2: same-path bind mounts through the real broker

It bears on ASM-02, ASM-04 and ASM-05 ([../../assumptions.md](../../assumptions.md)). It is no `lab/` experiment, so it did not decide the rows; the `lab/` experiments of 2026-12-20 did ([../lab-verdicts.md](../lab-verdicts.md)).

Run on 2026-12-20 in this research session's sandbox: Docker Engine 29.10.2 (cgroup v2, runc),
kernel 6.8.0. The sandbox itself is a container in a user namespace (uid 0 maps to 100000, 65536 ids),
with its own dockerd, so "the host" below is that sandbox. Image: `python:3.12-slim`.

The scripts are kept here as code blocks, not as files: the repository's architecture test refuses any
host shell script outside the installation and the launchers (rule 32, INST-100). To run one again,
save each block under its name in one directory and run the `.sh` from there.

## Output

```text
(a) a directory the services container made at the same path as on the host
    sandbox.create -> {"result": {"id": "fde23c247e41f58c9b5c0fe3d591ff4cbb9006a7bc5b7b9f7d03a846eaf275ed"}}
    sandbox.start -> {"out": "written-in-services-container\n"}
    sandbox.start -> {"exit": 0}
(b) a path that exists only inside the services container (its own /tmp, not the host's)
    sandbox.create -> {"error": "refused: mount source '/tmp/only-here': No such file or directory", "refused": true}
(c) the same directory, but named by the path it has inside the services container (/state)
    sandbox.create -> {"error": "refused: mount source '/state/run2': outside the directories the broker mounts from (/home/node, /tmp, /var/tmp)", "refused": true}
(d) a unix socket the services container listens on, mounted into an agent container
    sandbox.create -> {"result": {"id": "88b0647a7f482e4e69a0fa2f4772a57fc6253c2de4059a8fd0268ca7efcd7d68"}}
    sandbox.start -> {"out": "agent container got: hello from the services container (pid 69)\n"}
    sandbox.start -> {"exit": 0}
(e) an image outside claude-agent / claude-sandbox-* (a services image named otherwise)
    sandbox.create -> {"error": "refused: image 'python:3.12-slim' (claude-agent[:\u2026], claude-sandbox-\u2026[:\u2026], or an image's id)", "refused": true}
(f) a container as another uid (1234): the socket's mode refuses it
PermissionError: [Errno 13] Permission denied
(g) a container as root: past the socket's mode (DAC override), but SO_PEERCRED says uid 0 and the broker closes
ConnectionResetError: [Errno 104] Connection reset by peer
```

## Scripts

### `e2_broker_paths.sh`

```sh
#!/bin/sh
# E2: same-path bind mounts through the real broker (problem 2). The broker runs here as the test
# user in its test mode (--no-bind: it checks a source exactly as as root, but hands docker the
# checked path rather than a staged bind of the open file). A "services" container, as the user's
# uid, reaches it through the bind-mounted socket and asks it to mount paths it made.
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../../.." && pwd)
img=python:3.12-slim; uid=$(id -u); gid=$(id -g); user=$(id -un)
b=/tmp/exp-e2; st=$HOME/.local/state/cs-exp; other=$HOME/cs-exp-other
rm -rf $b $st $other; mkdir -p $b $st $other; chmod 700 $b
docker rm -f e2-agent-1 e2-agent-2 e2-agent-3 >/dev/null 2>&1
docker tag $img claude-sandbox-exp:latest
python3 -I "$repo/src/broker/broker.py" --user "$user" --socket $b/broker.sock --stage-dir $b/stage --no-bind & brk=$!
sleep 1
svc() {  # a command in a "services" container: the user's uid, the broker's socket, state at the same path
  docker run --rm --user $uid:$gid -e HOME=$HOME -v $b:$b -v $st:$st -v $other:/state -v "$here:/e:ro" $img sh -c "$1"
}
ask="python3 /e/broker_client.py $b/broker.sock"
create() {  # name, mount source, mount target, command words
  name=$1 src=$2 dst=$3; shift 3
  python3 -c 'import json,sys; n,s,t,*c=sys.argv[1:]; print(json.dumps({"name":n,"image":"claude-sandbox-exp:latest","mounts":[{"source":s,"target":t}],"command":c,"network":"none"}))' "$name" "$src" "$dst" "$@"
}
echo "(a) a directory the services container made at the same path as on the host"
svc "mkdir -p $st/run1 && echo written-in-services-container > $st/run1/f && $ask sandbox.create '$(create e2-agent-1 $st/run1 /run/x cat /run/x/f)' && $ask sandbox.start '{\"id\":\"e2-agent-1\",\"attach\":true}'"
echo "(b) a path that exists only inside the services container (its own /tmp, not the host's)"
svc "mkdir -p /tmp/only-here && $ask sandbox.create '$(create e2-agent-2 /tmp/only-here /run/x true)'"
echo "(c) the same directory, but named by the path it has inside the services container (/state)"
svc "mkdir -p /state/run2 && $ask sandbox.create '$(create e2-agent-2 /state/run2 /run/x true)'"
echo "(d) a unix socket the services container listens on, mounted into an agent container"
svc "mkdir -p $st/run3 && cp /e/unix_connect.py $st/run3/ && (python3 /e/unix_echo.py $st/run3/s.sock &) && sleep 1 && $ask sandbox.create '$(create e2-agent-3 $st/run3 /run/svc python3 /run/svc/unix_connect.py /run/svc/s.sock)' && $ask sandbox.start '{\"id\":\"e2-agent-3\",\"attach\":true}'"
echo "(e) an image outside claude-agent / claude-sandbox-* (a services image named otherwise)"
svc "$ask sandbox.create '{\"name\":\"e2-agent-4\",\"image\":\"python:3.12-slim\"}'"
echo "(f) a container as another uid (1234): the socket's mode refuses it"
docker run --rm --user 1234:1234 -v $b:$b -v "$here:/e:ro" $img python3 /e/broker_client.py $b/broker.sock image.list '{}' 2>&1 | tail -1
echo "(g) a container as root: past the socket's mode (DAC override), but SO_PEERCRED says uid 0 and the broker closes"
docker run --rm -v $b:$b -v "$here:/e:ro" $img sh -c "python3 /e/broker_client.py $b/broker.sock image.list '{}' && echo '    (no answer: closed)'" 2>&1 | tail -1
kill $brk; for n in 1 2 3 4; do docker rm -f e2-agent-$n >/dev/null 2>&1; done
```

### `broker_client.py`

```python
"""E2: one request to the broker ({"v":1,"op","args"}, one a connection), its frames printed with
any base64 output decoded. Standard library only, as layer 2's BrokerDocker speaks it.
    broker_client.py SOCKET OP JSON_ARGS"""
import base64, json, socket, sys
c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
c.connect(sys.argv[1])
c.sendall((json.dumps({"v": 1, "op": sys.argv[2], "args": json.loads(sys.argv[3])}) + "\n").encode())
for line in c.makefile("rb"):
    msg = json.loads(line)
    for key in ("out", "err", "stdout", "stderr"):
        if isinstance(msg.get(key), str):
            msg[key] = base64.b64decode(msg[key]).decode(errors="replace")
    print("   ", sys.argv[2], "->", json.dumps(msg)[:300])
```

### `unix_echo.py`

```python
"""E2: a service-side unix socket (as a run socket or credproxy socket is) that answers once."""
import os, socket, sys
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind(sys.argv[1]); s.listen(1); s.settimeout(60)
c, _ = s.accept(); c.sendall(f"hello from the services container (pid {os.getpid()})\n".encode()); c.close()
```

### `unix_connect.py`

```python
import socket, sys
c = socket.socket(socket.AF_UNIX); c.connect(sys.argv[1]); print("agent container got:", c.recv(200).decode().strip())
```
