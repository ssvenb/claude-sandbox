---
tests: [ASM-07]
verdict: confirmed
---

# 007: a pid as a JSON number across PID namespaces

Extends the wiki's [E1](../../research/docker-stack/experiments/e1-peercred.md), which showed only
that a container's pids differ from the host's; this runs both halves between two containers.

## Assumption

> A pid handed as a JSON number from one container to another names a different process (or none) in the receiver's `/proc` when each has its own PID namespace, and the same process when the receiver runs with `--pid container:<sender>`.

Source: [ASM-07](../../research/assumptions.md), page [findings/02-same-paths.md](../../research/docker-stack/findings/02-same-paths.md#pids).

## Hypothesis

A sender container starts a child whose argv carries a unique marker and writes `{"pid": N,
"marker": …}` to a shared file (as `open_run` hands a run's pid). A receiver checking
`/proc/N/cmdline` (as `server/__init__.py` checks `/proc/<pid>/stat`) finds no process or another one
in its own PID namespace, and the marked process with `--pid container:lab007-sender`. It fails if
an own-namespace receiver finds the marker, or the shared-namespace receiver does not.

## Criteria

- **Confirmed**: own PID namespace → no such pid or a process without the marker; `--pid container:` → the marker.
- **Refuted**: otherwise.

## Timebox

20 minutes. Used: about 5.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic.
- `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`, every
  container `--user 999:1000`. Standard library only (`deps.txt`).
- Nested sandbox: this sandbox is a container in a user namespace (uid 0 → 100000, 65536 ids) with its
  own dockerd; user `node` uid 999 gid 1000 in the docker group.
- Receivers: a fresh container; a "busy" container already running a few `sleep`s; a container with
  `--pid container:lab007-sender`; the sandbox host itself; a container with `--pid host`.

## How to run

`./run.sh` (output in `results/run.log`).

## Results

Raw: [results/run.log](results/run.log).

```text
sender: run pid=66 marker=lab007-run-1-1797777539870752587 (in the sender's PID namespace)
  JSON handed: {"pid": 66, "marker": "lab007-run-1-1797777539870752587"}
  [own PID namespace, fresh container] /proc/66: no such process
  [own PID namespace, a container with processes] /proc/66: 66 (sleep) -> a DIFFERENT process: b'sleep 600 '
  [--pid container:lab007-sender] /proc/66: 66 (python3) -> SAME process (marker found)
  [the host (the sandbox's PID namespace)] /proc/66: no such process
  [--pid host] /proc/66: no such process
```

**Observations**: the same number 66 named nothing in a fresh container, an unrelated `sleep` in the
busy one (a false "alive" that a `/proc/<pid>/stat` check would accept), and the run itself only
under `--pid container:lab007-sender`. The host and `--pid host` do not see it as 66 either.

**Inference**: pid numbers in separate PID namespaces collide easily (both containers allocate from
the same small range), so a liveness check by number across namespaces is wrong both ways: a dead
run may look alive, a live one dead. Sharing one PID namespace fixes it.

## Verdict

**Confirmed** (both halves).

## Limits

- Nested sandbox; stand-in processes, not the real `open_run`. The collision on 66 depends on pid
  allocation and may land on "no such process" in another run; either result satisfies the criterion.
- `--pid host` was not tested as the sender's namespace (in A′ all processes share the container's).

## Implications for A′

A′ keeps every daemon, holder and job in one container and so one PID namespace: `open_run`'s pid
works unchanged. Option B would need `pid: container:<one>` (or `host`) on every service, as the
research says. The host-side thin client (ASM-20) must never hand pids into the container.
