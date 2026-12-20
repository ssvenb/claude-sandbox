---
tests: [ASM-12]
verdict: confirmed
---

# 012: the job runner in a container without systemd

Rebuilds the wiki's [E4](../../research/docker-stack/experiments/e4-no-systemd.md) under `lab/`, in
the host-side container's flags, and adds the check that nothing of a killed job is left.

## Assumption

> The job runner works in a container without systemd: `jobs.scopes()` returns `None`, a job runs and answers, and a job past its timeout is killed.

## Source

[research/docker-stack/findings/01-systemd.md](../../research/docker-stack/findings/01-systemd.md),
row ASM-12 of [research/assumptions.md](../../research/assumptions.md).

## Hypothesis

Run in a container with the A′ flags (`--user 999:1000 --userns host --network host --init
--cap-drop ALL --security-opt no-new-privileges`), the real `jobs.py` finds no systemd scope
(`scopes()` is `None`), still runs a job in a session of its own and returns its JSON answer, and kills
a job that outlives its 1 s timeout **together with every process it started** (a background child and
a `setsid` grandchild included). It fails if `scopes()` returns words, if a job does not answer, if
the timeout does not fire, or if any of the job's processes is left.

## Criteria

- **Confirmed**: in the container, `scopes()` is `None`, a job answers `42`, its pid equals its sid and
  pgid (own session), the timed-out job raises `timeout` after about 1 s, and no `sleep 317` is left.
- **Refuted**: any of these fails in the container.

## Timebox

30 minutes. Took about 15.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic, commit 5bfd281b.
- Image `python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534`
  (Python 3.13.18), via this directory's `Dockerfile` (the dependency file: the job runner needs
  Python's standard library alone).
- The checkout is mounted read-only at its own path, and the real
  `src/services/interface/server/jobs.py` is the system under test (`probe.py` imports it from there).
- This sandbox is itself a container in a user namespace (uid 0 → 100000, 65536 ids) with its own
  dockerd. The user is `node`, uid 999, gid 1000. Its PID 1 is `docker-init`, not systemd:
  `systemd-run` is installed but no user manager runs.

## How to run

`./run.sh` (needs Docker). It writes `results/run.log`.

## Results

[results/run.log](results/run.log), verbatim:

```text
== (a) in the container: --user 999:1000 --userns host --network host --init --cap-drop ALL --security-opt no-new-privileges
probe pid=55 uid=999 pid1='/sbin/docker-init -- python3 -I /workspace/lab/012-jobs-no-systemd/probe.py /workspace'
jobs.scopes() -> None
a job's answer -> 42
a job's [pid, sid, pgid] -> [57, 57, 57] (probe's sid 1): own session = True
a job past its timeout -> timeout: the job ran longer than 1 s, and was killed (after 1.0 s)
processes left of it -> none
== (b) on this machine (the sandbox, systemd-run installed, no user manager), the system python3
jobs.scopes() -> None
...  (the same four lines)
```

**Observations**: in the container, every criterion holds. The `setsid` grandchild, which has
left the job's session and process group, was killed too, because `kill()` also walks parent links in
`/proc`. On the sandbox itself, where `systemd-run` exists but no user manager answers, `scopes()` is
also `None`: the probe `systemd-run --user --scope … true` fails, and the runner falls back.

**Inference**: the fallback in `jobs.py:57` ("None where it does not (a container …)") is the path
a host-side container takes. Timeouts (SVC-42) and the kill of what a job started do not depend on
systemd.

## Verdict

**Confirmed.**

## Limits

- The 64 MiB cap (SVC-43) was not exercised here. The code enforces it in the same read loop as the
  timeout, without systemd, but this experiment did not run it.
- A container with only the A′ flags: no supervisor, no service daemon around the job (see
  [013](../013-holder-survives-restart/README.md) for that).
- Nested sandbox, not a real host. Nothing in the job runner depends on it beyond `/proc`.

## Implications for A′

The job runner needs no change to work in the host-side container. Only SVC-38 (jobs that outlive a
daemon restart) needs another home than a systemd scope, which
[013](../013-holder-survives-restart/README.md) tests.
