---
tests: [ASM-34]
verdict: refuted
---

# 034: a job executor in the run's job container, with today's job runner

## Assumption

> A job executor in a run's job container, running today's job runner (`jobs.run`) on a service's request over the run's network, kills a job past its timeout with every process it started and one past 64 MiB of output, and answers a trivial job within 0.3 s of the same job run by the job runner in the service's own container.

Source: [ASM-34](../../research/assumptions.md), page
[research/compose-stack/findings/04-processes.md](../../research/compose-stack/findings/04-processes.md)
("Where jobs run", J3; condition C5 of [findings/03](../../research/compose-stack/findings/03-identity.md)).

## Hypothesis

An executor ([executor.py](executor.py)) in a job container (uid 1000, `--cap-drop ALL`,
`no-new-privileges`, read-only root, `--init`) runs each request from a service container on the
same isolated internal network through an unchanged copy of `jobs.run`. A job past its timeout is
killed with every process it started: its children, a grandchild in a session of its own, and a
double-forked grandchild that has left the job's tree. A job past 64 MiB of answer or of standard
error is killed. A trivial job answers within 0.3 s of the same job run by `jobs.run` in the service's
container (median and p95 of 200 each). It fails if any process the job started outlives the kill, if
a limit is not enforced, or if the gap exceeds 0.3 s.

## Criteria

- Confirmed: timeout and too_large errors as today, no process of a killed job left in the job
  container, and remote − local ≤ 0.3 s at median and p95.
- Refuted: any of them fails.
- Inconclusive: the stand-in cannot run it.

## Timebox

25 minutes. Used: about 25.

## Setup and versions

- Stand-in host: a privileged `docker:29-dind` container, Engine 29.10.2, iptables backend
  ([stand.sh](stand.sh), [Dockerfile](Dockerfile)), in this sandbox (Docker 29.10.2 in a Sysbox user
  namespace, kernel 6.8.0-136-generic). Inner image `python:3.12-alpine` (pinned digest).
- [cs/server/jobs.py](cs/server/jobs.py) is a **verbatim copy** of `src/services/interface/server/jobs.py` at
  commit 1805d052 (`diff` empty). [cs/wire.py](cs/wire.py) copies the two names it imports from `wire.py`
  (`TOKEN_VARIABLE`, `Error`). Nothing of the product is imported.
- Network `hooks-R`: `--internal`, `gateway_mode_ipv4=isolated`. Containers `job` (the executor) and
  `svc` (the service's stand-in, running [bench.py](bench.py)) both have the flags above. `jobs.scopes()`
  is `None` in the container (no systemd), as in lab/012.
- [bench.py](bench.py): 200 runs each of `sh -c 'echo 1'` and `python3 -c 'print(1)'`, by `jobs.run` in
  `svc` (local) and through the executor (remote, a new TCP connection per job). Then, through the
  executor: a 2 s timeout on `sleep 1001 & sleep 1002 & setsid sleep 1003 & sleep 1004`; a 2 s timeout on
  `(setsid sh -c 'sleep 1005 &' &); sleep 1006` (a double fork: `sleep 1005` is reparented to PID 1, in a
  session of its own); 70 MB to stdout; 70 MB to stderr.
- Variant b, [executor_sweep.py](executor_sweep.py): the same executor, plus a sweep. When its last running
  job ends, it kills every process of the container outside its own session and PID 1's.

## How to run

`./run.sh` (about 1 minute; `N=200` by default). Writes [results/run.log](results/run.log).

## Results

Raw: [results/run.log](results/run.log).

```text
executor: executor ready, uid 1000 systemd scopes: None
trivial job echo ['sh', '-c', 'echo 1'], 200 runs each: local {'median': 0.0006, 'p95': 0.0009, 'max': 0.0017}  remote {'median': 0.0013, 'p95': 0.0023, 'max': 0.0034}  remote-local median +0.0007 s, p95 +0.0014 s
trivial job python ['python3', '-c', 'print(1)'], 200 runs each: local {'median': 0.0186, 'p95': 0.0208, 'max': 0.0323}  remote {'median': 0.0196, 'p95': 0.0221, 'max': 0.0308}  remote-local median +0.0010 s, p95 +0.0013 s
timeout job (children, a setsid grandchild): {'error': ['timeout', 'the job ran longer than 2 s, and was killed']} after 2.01 s
timeout job (a double-forked setsid escapee): {'error': ['timeout', 'the job ran longer than 2 s, and was killed']} after 2.00 s
answer past 64 MiB: {'error': ['too_large', 'the job answered more than 64 MiB, and was killed']} after 0.32 s
standard error past 64 MiB: {'error': ['too_large', 'the job wrote to its standard error more than 64 MiB, and was killed']} after 0.32 s
processes left in the job container (ps):
  PID   PPID  PGID  SID   COMMAND
      1     0     1     1 /sbin/docker-init -- python3 /x/executor.py
     67     1    67     1 python3 /x/executor.py
    881     1   880   880 sleep 1005
after 'docker rm -f job' (the run's end), sleeps left in the stand-in: 0
--- variant b: the executor with a sweep when idle (executor_sweep.py)
escapee job: {'error': ['timeout', 'the job ran longer than 2 s, and was killed']}
executor's log: executor (sweep) ready, uid 1000 swept 74
processes left in the job container:
      1     0     1     1 /sbin/docker-init -- python3 /x/executor_sweep.py
     69     1    69     1 python3 /x/executor_sweep.py
```

Observations:

- Latency: the executor adds about **1 ms** (median) and under 2 ms (p95) over `jobs.run` in the
  service's own container. The bound is 300 ms.
- The 64 MiB limits hold for answer and standard error, and the timeout error comes at 2.0 s.
- Children and a `setsid` grandchild (`sleep 1001`–`1004`) are gone after the timeout kill.
- **A double-forked grandchild in a session of its own (`sleep 1005`, parent PID 1) outlives the
  kill.** `jobs.kill()` looks for descendants, the job's group and the job's session. This process is
  none of them. Today it is held only by the job's systemd scope, and there is none in a container
  (`scopes: None`). It lived until the job container was removed.
- Variant b's sweep killed it (`swept 74`) and left only the executor.

## Verdict

**Refuted** as stated, for one clause: with today's `jobs.run` unchanged, a job past its timeout is
**not** killed with every process it started. A double-forked escapee survives until the job container
ends. The rest holds in the stand-in: the 64 MiB limits, the kill of the job's group, session and
descendants, and the latency (about +1 ms against the 0.3 s bound). Variant b, an executor that sweeps
its container whenever no job runs, closes the gap.

## Limits

- One stand-in, Engine 29.10.2, no systemd. On today's host deployment the systemd user scope
  catches the escapee, which this does not test.
- The sweep kills only when no job is running. A long-running job (a run job, a `Worker`) keeps
  escapees of other jobs alive until it ends. A per-job record of what each job started (a cgroup per
  job, which needs delegation) would be exact, and was not tried.
- Same uid everywhere: a job could kill the executor itself, as it could kill its service today.
  That is SVC-33's guardrail-not-boundary, unchanged.

## Implications

- The executor design (J3) works: moving jobs out of the service containers costs about 1 ms a job.
- Without systemd scopes, the executor needs a sweep (variant b), or one job container per long
  job, to keep "every process it started" (SVC-42). For per-run `job-<R>` containers the run's end
  is a backstop. The static `jobs` executor has none, so it needs the sweep.
- Escapees of the same uid in a job container stay on that container's networks only (`hooks-<R>`,
  `egress`), so C5 still holds while they live.
