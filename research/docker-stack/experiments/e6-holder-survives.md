**Feasibility:** no assumptions

# E6: a holder outlives its daemon's restart inside one container

It bears on ASM-13, in part ([../../assumptions.md](../../assumptions.md)). It is no `lab/` experiment, so it did not decide the rows; the `lab/` experiments of 2026-12-20 did ([../lab-verdicts.md](../lab-verdicts.md)).

Run on 2026-12-20 in this research session's sandbox: Docker Engine 29.10.2 (cgroup v2, runc),
kernel 6.8.0. The sandbox itself is a container in a user namespace (uid 0 maps to 100000, 65536 ids),
with its own dockerd, so "the host" below is that sandbox. Image: `python:3.12-slim`.

The scripts are kept here as code blocks, not as files: the repository's architecture test refuses any
host shell script outside the installation and the launchers (rule 32, INST-100). To run one again,
save each block under its name in one directory and run the `.sh` from there.

## Output

```text
before:
    pid=1 ppid=0 pgid=1 sid=1 /sbin/docker-init -- sleep infinity
    pid=67 ppid=1 pgid=67 sid=1 sleep infinity
    pid=68 ppid=0 pgid=68 sid=68 python3 -c import subprocess, time
subprocess.Popen(["sleep"
    pid=74 ppid=68 pgid=74 sid=74 sleep 600
    killed process group 68 (time.sleep(601))
after:
    pid=1 ppid=0 pgid=1 sid=1 /sbin/docker-init -- sleep infinity
    pid=67 ppid=1 pgid=67 sid=1 sleep infinity
    pid=74 ppid=1 pgid=74 sid=74 sleep 600
after docker stop: the container exited, and every process in it with it
```

## Scripts

### `e6_holder_survives.sh`

```sh
#!/bin/sh
# E6: inside one container with an init (docker --init: tini, as compose's `init: true`), a "daemon"
# that starts a "holder" in a session of its own (start_new_session=True, as sessions.py and jobs.py
# do) is killed with its whole process group, as a supervisor's restart of it would: the holder
# lives on, reparented to the init. A `docker stop` of the container then ends it too (problem 1).
here=$(cd "$(dirname "$0")" && pwd); img=python:3.12-slim
docker rm -f e6 >/dev/null 2>&1
docker run -d --name e6 --init --user $(id -u):$(id -g) -v "$here:/e:ro" $img sleep infinity >/dev/null
docker exec -d e6 python3 -c 'import subprocess, time
subprocess.Popen(["sleep", "600"], start_new_session=True)  # the holder
time.sleep(601)  # the daemon'
sleep 2
echo "before:"; docker exec e6 python3 /e/e6_procs.py list
docker exec e6 python3 /e/e6_procs.py kill "time.sleep(601)"
sleep 1
echo "after:"; docker exec e6 python3 /e/e6_procs.py list
docker stop -t 2 e6 >/dev/null; echo "after docker stop: the container $(docker inspect -f '{{.State.Status}}' e6), and every process in it with it"
docker rm -f e6 >/dev/null
```

### `e6_procs.py`

```python
"""E6 helper, in the container: `list` its processes (pid ppid pgid sid name); `kill NAME` the
process group of the process named NAME's marker (a supervisor's restart of a daemon)."""
import os, signal, sys
from pathlib import Path
def procs():
    for p in Path("/proc").glob("[0-9]*"):
        try:
            f = (p / "stat").read_text().rsplit(")", 1)[1].split()
            cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode().strip()
            yield int(p.name), int(f[1]), int(f[2]), int(f[3]), cmd
        except (OSError, ValueError):
            pass
if sys.argv[1] == "list":
    for pid, ppid, pgid, sid, cmd in sorted(procs()):
        if "e6_procs" not in cmd:
            print(f"    pid={pid} ppid={ppid} pgid={pgid} sid={sid} {cmd[:60]}")
else:
    pid = next(p for p, _, _, _, cmd in procs() if sys.argv[2] in cmd and "e6_procs" not in cmd)
    os.killpg(pid, signal.SIGTERM); print(f"    killed process group {pid} ({sys.argv[2]})")
```
