---
tests: [ASM-18]
verdict: confirmed
---

# 018: the web UI's update restarts every program, and itself last, through the supervisor

Builds on [013](../013-holder-survives-restart/README.md), which uses the same supervisor and scenario,
copied here. That in turn rebuilds the wiki's
[E6](../../research/docker-stack/experiments/e6-holder-survives.md).

## Assumption

> The web UI's update, run inside the host-side container, restarts each service program and last the web server itself through the supervisor's restart interface (no `systemctl`), and the running sessions survive it.

## Source

[research/docker-stack/findings/07-redesign.md](../../research/docker-stack/findings/07-redesign.md)
(7.1), row ASM-18 of [research/assumptions.md](../../research/assumptions.md).

## Hypothesis

In one host-side-like container, a supervisor runs the **six real service daemons** (sandbox,
credentials, plugin data, agent, poll, credproxy) and a web server. An update asked of the web server
over the host's loopback runs the real `drivers/web/domain/system.py` `sync()`
(`git pull --ff-only origin main`, `install.sh --yes`). It then asks the supervisor's control socket to
restart each other program in turn, answers, and has the supervisor restart the web server last. After
it, every program has a new pid and answers, the checkout has moved on, and a terminal session and a
run's job started before the update are the same processes, taken back by the new sandbox daemon. It
fails if a program does not come back, if the web server cannot restart itself through the
supervisor, or if the session or the job dies or is not taken back.

## Criteria

- **Confirmed**: all seven programs have new pids after the update. All six daemons answer `hello`.
  The web server answers from its new pid. The checkout is at origin's new commit. The holder, its
  process and the job are alive and unchanged. The session is `working` and growing. The job's
  token-signed call is accepted, and `stage` returns the run's spec.
- **Refuted**: any of these fails.

## Timebox

1 hour. Took about 40 minutes.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic, commit 5bfd281b.
- Image: `python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534`
  plus Debian's git, via `Dockerfile`. It logged `Python 3.13.18 git version 2.47.3`.
- Container flags: `--user 999:1000 --userns host --network host --init --cap-drop ALL
  --security-opt no-new-privileges`, with `/tmp` at `/tmp` and the checkout read-only at its own path.
  The lab's HOME, `/tmp/lab018/home`, holds the environment file and the service key, as install.sh
  writes them.
- Programs (`programs.json`, written by `run.sh`): the six daemons as their `service.json` names them,
  with the driver interface's job command appended for poll and credproxy (`"jobs": true`). The
  seventh program is `web.py`.
- `web.py` is a **stand-in** for the web UI's server. The real one needs the venv (FastAPI) and its
  built pages. It imports and calls the **real** `domain.system.sync()`, with `paths.ROOT` pointed at a
  lab clone (`/tmp/lab018/checkout`, one commit behind a local origin, whose `install.sh` is a
  stand-in that only echoes: [ASM-19](../../research/assumptions.md) is about the real install).
  Then it restarts each other program, answers, and finally restarts itself, as `system.py` orders it
  (other units first, its own last, after its answer is out).
- This sandbox is itself a container in a user namespace (uid 0 → 100000, 65536 ids) with its own
  dockerd. The user is `node`, uid 999, gid 1000. Origin is advanced by a `git fetch` into the bare
  repository, because this sandbox's pre-push hook refuses any push but its own branch.

## How to run

`./run.sh` (needs Docker). It writes `results/run.log`.

## Results

[results/run.log](results/run.log), abridged:

```text
== (2) the programs before the update (supervisor status); the web server, from the host's loopback
    supervisor -> {"sandbox": 54, "credentials": 56, "plugin-data": 58, "agent": 60, "poll": 62, "credproxy": 64, "web": 66}
    GET http://127.0.0.1:18718/ -> {"pid": 66, ...}
   checkout at: a61dd0a one
== (3) the update, asked of the web server from the host: POST /update
    POST http://127.0.0.1:18718/update -> {"sync": {"restarting": false, "failed": []}, "restarted": [{"name": "sandbox", "old": 54, "new": 142}, {"name": "credentials", "old": 56, "new": 146}, {"name": "plugin-data", "old": 58, "new": 150}, {"name": "agent", "old": 60, "new": 154}, {"name": "poll", "old": 62, "new": 158}, {"name": "credproxy", "old": 64, "new": 162}], "then": "web restarts itself, last"}
== (4) after it
    supervisor -> {"sandbox": 142, "credentials": 146, "plugin-data": 150, "agent": 154, "poll": 158, "credproxy": 162, "web": 169}
    GET http://127.0.0.1:18718/ -> {"pid": 169, ...}
   checkout at: b6e42ff two
    sessions     hello -> sandbox        (and credentials, plugin-data, agent, poll, credproxy)
  run 0a1b2c:
    holder  pid=90   the same process alive: True; its parent: 1
    process pid=91   the same process alive: True; its parent: 90
    job     pid=97   the same process alive: True; its parent: 1
    snapshot -> printed 183 bytes (was 45), last: 0a1b2c tick 12; exit=None lost=False status=working
    the job calls the daemon back (staged, its token) -> {"ok": null}
    stage(run, wait 10) -> {'ok': {'entries': [], 'build': []}}
== the supervisor's log
    supervisor: restarted sandbox (group): 54 -> 142   … credproxy (group): 64 -> 162
    supervisor: restarted web (group): 66 -> 169
```

**Observations**

- Every criterion holds. The six daemons restarted one after the other, then the web server (66 → 169)
  through the same control socket. It asked for its own restart after its answer had gone out, and the
  supervisor recognised the caller as the program to restart (its peer's process group) and answered
  before killing it.
- The real `sync()` ran `git pull --ff-only origin main` in the container as uid 999 (`one` → `two`) and
  the stand-in `install.sh --yes`. It then returned `{"restarting": false, "failed": []}`: **as written
  today, it restarts nothing in a container.** It restarts only under systemd (`if not
  os.environ.get("INVOCATION_ID")`) and only with `systemctl --user`. The restarts above were done by
  the stand-in's own code, which calls the supervisor.
- The session and the run's job survived the update and were taken back, as in 013.

**Inference**: the supervisor's restart interface is enough to carry the update's restart order
(WEB-236: the drivers' units, WEB-280: itself last, after the answer). `system.py` needs a second
branch next to its systemd one: "under the supervisor (its control socket is there), ask it". It also
needs the supervisor to tell which program the caller is, which SO_PEERCRED and the process group
give.

## Verdict

**Confirmed**: the redesigned update path works in the container, and sessions survive it. The update
code as it is today does not restart anything there, which is the redesign the wiki already lists
(7.1).

## Limits

- The web server is a stand-in. The real `drivers/web` server (FastAPI under uvicorn, `serve.sh`) was
  not run under the supervisor. Its own update endpoint and WEB-238's failure messages were not
  exercised.
- install.sh is a stand-in. The real in-container part (uv sync, web build) is ASM-19's.
- The delegation service (the orchestrator driver's unit) was not among the programs.
- A daemon that fails to come back was not tested (WEB-238/239's failure reporting).
- The run's job is a stand-in started by the real `jobs.start`. The session runs a shell loop, not an
  agent container.
- Nested sandbox, not a real host.

## Implications for A′

The update keeps sessions alive across a code update in A′ (WEB-36 for code updates), provided that:

- `drivers/web/domain/system.py` gains a supervisor branch (no `INVOCATION_ID`, no `systemctl`);
- the supervisor restarts by process group and can restart its caller after answering it.

That is phase 5 of [migration.md](../../research/docker-stack/migration.md), and its 2–3 day estimate
looks adequate for the restart part.
