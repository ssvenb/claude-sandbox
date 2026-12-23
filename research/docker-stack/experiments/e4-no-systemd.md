**Feasibility:** no assumptions

# E4: the job runner in a container without systemd

It bears on ASM-12 ([../../assumptions.md](../../assumptions.md)). It is no `lab/` experiment, so it did not decide the rows; the `lab/` experiments of 2026-12-20 did ([../lab-verdicts.md](../lab-verdicts.md)).

Run on 2026-12-20 in this research session's sandbox: Docker Engine 29.10.2 (cgroup v2, runc),
kernel 6.8.0. The sandbox itself is a container in a user namespace (uid 0 maps to 100000, 65536 ids),
with its own dockerd, so "the host" below is that sandbox. Image: `python:3.12-slim`.

The scripts are kept here as code blocks, not as files: the repository's architecture test refuses any
host shell script outside the installation and the launchers (rule 32, INST-100). To run one again,
save each block under its name in one directory and run the `.sh` from there.

## Output

```text
    jobs.scopes() -> None
    a job: 42
    a job past its timeout: timeout - the job ran longer than 1 s, and was killed
```

## Scripts

### `e4_no_systemd.sh`

```sh
#!/bin/sh
# E4: the job runner and the holder in a container without systemd (problem 1): what scope words
# they find, and that a job still runs with its timeout (jobs.run kills it past it).
repo=$(cd "$(dirname "$0")/../../.." && pwd)
docker run --rm --user $(id -u):$(id -g) -v "$repo:$repo:ro" -w "$repo/src" python:3.12-slim python3 -c '
from services.interface.server import jobs
from services.interface.wire import Error
print("    jobs.scopes() ->", jobs.scopes())
print("    a job:", jobs.run(["python3", "-c", "print(42)"], {"PATH": "/usr/local/bin:/usr/bin:/bin"}, None, 5))
try:
    jobs.run(["sleep", "30"], {"PATH": "/usr/bin:/bin"}, None, 1)
except Error as e:
    print("    a job past its timeout:", e.kind, "-", e)
'
```
