**Feasibility:** no assumptions

# E1: SO_PEERCRED across a bind-mounted unix socket

It bears on ASM-01 and, in part, ASM-07 ([../../assumptions.md](../../assumptions.md)). It is no `lab/` experiment, so it did not decide the rows; the `lab/` experiments of 2026-12-20 did ([../lab-verdicts.md](../lab-verdicts.md)).

Run on 2026-12-20 in this research session's sandbox: Docker Engine 29.10.2 (cgroup v2, runc),
kernel 6.8.0. The sandbox itself is a container in a user namespace (uid 0 maps to 100000, 65536 ids),
with its own dockerd, so "the host" below is that sandbox. Image: `python:3.12-slim`.

The scripts are kept here as code blocks, not as files: the repository's architecture test refuses any
host shell script outside the installation and the launchers (rule 32, INST-100). To run one again,
save each block under its name in one directory and run the `.sh` from there.

## Output

```text
server pid=6740 uid=999 socket mode=600
  [host process: my pid=6742 uid=999] -> SO_PEERCRED pid=6742 uid=999 gid=1000
  [container --user 999: my pid=1 uid=999] -> SO_PEERCRED pid=6801 uid=999 gid=1000
  [container --user 999 --pid host: my pid=7025 uid=999] -> SO_PEERCRED pid=7025 uid=999 gid=1000
client uid=1234: connect failed: [Errno 13] Permission denied
  [container as root: my pid=1 uid=0] -> SO_PEERCRED pid=7472 uid=0 gid=0
client uid=0: connect failed: [Errno 13] Permission denied
server pid=7827 uid=999 socket mode=666
  [host process: my pid=7829 uid=999] -> SO_PEERCRED pid=7829 uid=999 gid=1000
  [container --user 999: my pid=1 uid=999] -> SO_PEERCRED pid=7889 uid=999 gid=1000
  [container --user 999 --pid host: my pid=8107 uid=999] -> SO_PEERCRED pid=8107 uid=999 gid=1000
  [container --user 1234: my pid=1 uid=1234] -> SO_PEERCRED pid=8339 uid=1234 gid=1234
  [container as root: my pid=1 uid=0] -> SO_PEERCRED pid=8560 uid=0 gid=0
  [user namespace: uid 0 inside = 50000 outside: my pid=1 uid=0] -> SO_PEERCRED pid=8778 uid=50000 gid=50000
```

## Scripts

### `e1_peercred.sh`

```sh
#!/bin/sh
# E1: SO_PEERCRED across a bind-mounted unix socket (problem 3). Needs docker and python:3.12-slim.
here=$(cd "$(dirname "$0")" && pwd); img=python:3.12-slim; uid=$(id -u); gid=$(id -g)
for mode in 600 666; do
  d=/tmp/exp-e1-$mode; mkdir -p $d; chmod 755 $d
  python3 "$here/peercred_server.py" $d/s.sock $mode & srv=$!; sleep 1
  run() { docker run --rm -v $d:$d -v "$here:/e:ro" "$@"; }
  python3 "$here/peercred_client.py" $d/s.sock "host process"
  run --user $uid:$gid $img python3 /e/peercred_client.py $d/s.sock "container --user $uid"
  run --user $uid:$gid --pid host $img python3 /e/peercred_client.py $d/s.sock "container --user $uid --pid host"
  run --user 1234:1234 $img python3 /e/peercred_client.py $d/s.sock "container --user 1234"
  run $img python3 /e/peercred_client.py $d/s.sock "container as root"
  # What userns-remap or rootless Docker do: a user namespace whose uid 0 is 50000 outside (this test host is itself in a user namespace of 65536 ids, so 101000 cannot be mapped)
  # (privileged only so that unshare may write the map here; the client then runs unprivileged).
  run --privileged $img unshare --user --map-users=0:50000:1 --map-groups=0:50000:1 --setuid 0 --setgid 0 \
      python3 /e/peercred_client.py $d/s.sock "user namespace: uid 0 inside = 50000 outside"
  kill $srv 2>/dev/null; wait $srv 2>/dev/null
done
```

### `peercred_server.py`

```python
"""E1: a unix socket server that prints SO_PEERCRED (pid, uid, gid) of each client, as the broker
(src/broker/broker.py, peer_uid) and the service interface (server/__init__.py) read it.
    peercred_server.py SOCKET MODE   (MODE e.g. 600; ends after 20 s without a client)"""
import os, socket, struct, sys
path, mode = sys.argv[1], int(sys.argv[2], 8)
try:
    os.unlink(path)
except FileNotFoundError:
    pass
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind(path); os.chmod(path, mode); s.listen(8); s.settimeout(20)
print(f"server pid={os.getpid()} uid={os.getuid()} socket mode={mode:o}", flush=True)
while True:
    try:
        c, _ = s.accept()
    except socket.timeout:
        break
    pid, uid, gid = struct.unpack("3i", c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    said = c.recv(200).decode().strip()
    print(f"  [{said}] -> SO_PEERCRED pid={pid} uid={uid} gid={gid}", flush=True)
    c.close()
```

### `peercred_client.py`

```python
import os, socket, sys
c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    c.connect(sys.argv[1])
except OSError as e:
    print(f"client uid={os.getuid()}: connect failed: {e}"); sys.exit(0)
c.sendall(f"{sys.argv[2]}: my pid={os.getpid()} uid={os.getuid()}".encode()); c.close()
```
