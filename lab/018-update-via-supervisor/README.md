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
credentials, plugin data, agent, poll, credproxy) and the **real web UI server** (`drivers/web/main.py`,
FastAPI under uvicorn). An update asked of it through its **real route**, `POST /api/server/sync` over
the host's loopback, runs `sync()`: the real function's `git pull --ff-only origin main` and
`install.sh --yes`, then (the one lab change, the supervisor branch A′ needs) the supervisor's control
socket restarts each other program in turn. The server answers, and its own program is restarted last,
detached and a second late, as the real `sync()` does with `systemctl restart` of its own unit. After
it, every program has a new pid and answers, the real server answers from its new pid, the checkout has
moved on, and a terminal session and a run's job started before the update are the same processes,
taken back by the new sandbox daemon. It fails if a program does not come back, if the real server
cannot answer and then restart itself through the supervisor, or if the session or the job dies or is
not taken back.

## Criteria

- **Confirmed**: the real route answers `200 {"restarting": true, "failed": []}`. All seven programs
  have new pids after the update. All six daemons answer `hello`. The real server answers
  `GET /api/state` from its new pid. The checkout is at origin's new commit. The holder, its process
  and the job are alive and unchanged. The session is `working` and growing. The job's token-signed
  call is accepted, and `stage` returns the run's spec.
- **Refuted**: any of these fails, other than through the lab's own scaffolding.

## Timebox

1 hour for the first run (stand-in web server), about 40 minutes. 45 more minutes for the re-run with the real server after review round 1; took about 30.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic; the run logged commit ecb764a5
  (the code under test is that of 5bfd281b's `drivers/web` and `src/services`, unchanged since).
- Image: [021](../021-host-image/README.md)'s host image `claude-sandbox-host:lab021` (built by its
  `run.sh` if missing): the locked venv at `/opt/venv` (FastAPI, uvicorn), `Python 3.13.5`,
  `git version 2.47.3`.
- Container flags: `--user 999:1000 --userns host --network host --init --cap-drop ALL
  --security-opt no-new-privileges`, with `/tmp` at `/tmp` and the checkout read-only at its own path.
  The lab's HOME, `/tmp/lab018/home`, holds the environment file and the service key, as install.sh
  writes them.
- Programs (`programs.json`, written by `run.sh`): the six daemons as their `service.json` names them,
  with the driver interface's job command appended for poll and credproxy (`"jobs": true`). The
  seventh, `web`, is `web_real.py --port 18718`: it runs the **real** `drivers/web/main.py`
  (`runpy`, as `serve.sh` would with the venv's Python) after replacing one function,
  `domain.system.sync`, by `lab_sync`, a lab copy of it. Its steps up to the restart are the real
  function's, in a lab clone (`/tmp/lab018/checkout`, one commit behind a local origin; its
  `install.sh` a stand-in that only echoes: ASM-19 is about the real install). Where the real one
  returns `{"restarting": false}` outside systemd, the copy asks the supervisor to restart each other
  program, then starts `ctl.py … restart web` detached and a second late (the real `system.later()`),
  and answers `{"restarting": true, "failed": […]}` (the real `Synced` model).
- `supervisor.py` (~150 lines, from 013): starts each program in a session and process group of its
  own, and restarts one on its control socket by SIGTERM to that process group only (SIGKILL 10 s on).
- This sandbox is itself a container in a user namespace (uid 0 → 100000, 65536 ids) with its own
  dockerd. The user is `node`, uid 999, gid 1000. Origin is advanced by a `git fetch` into the bare
  repository, because this sandbox's pre-push hook refuses any push but its own branch.
- History: the first run (commit ecb764a5 of this branch) used a stand-in web server (`web.py`), which
  the review rightly found did not carry the server's self-restart. It is replaced here by the real
  server.

## How to run

`./run.sh` (needs Docker). It writes `results/run.log`.

## Results

[results/run.log](results/run.log), abridged:

```text
image: claude-sandbox-host:lab021 sha256:a507fa812155 Python 3.13.5 git version 2.47.3
== (2) the programs before the update (supervisor status); the web server, from the host's loopback
    supervisor -> {"sandbox": 55, "credentials": 57, "plugin-data": 59, "agent": 61, "poll": 63, "credproxy": 65, "web": 67}
    GET http://127.0.0.1:18718/api/state -> 200 {"projects":[],"groups":[],…,"sessions":[]}
   checkout at: 3d849a6 one
== (3) the update, asked of the web server from the host: POST /api/server/sync (the real route)
    POST http://127.0.0.1:18718/api/server/sync -> 200 {"restarting":true,"failed":[]}
== (4) after it
    supervisor -> {"sandbox": 151, "credentials": 155, "plugin-data": 159, "agent": 163, "poll": 167, "credproxy": 171, "web": 195}
    GET http://127.0.0.1:18718/api/state -> 200 {"projects":[],"groups":[],…,"sessions":[]}
   checkout at: 0037231 two
    sessions     hello -> sandbox        (and credentials, plugin-data, agent, poll, credproxy)
  run 0a1b2c:
    holder  pid=100  the same process alive: True; its parent: 1
    process pid=101  the same process alive: True; its parent: 100
    job     pid=107  the same process alive: True; its parent: 1
    run     pid=105  the same process alive: True; its parent: 1
    snapshot -> printed 183 bytes (was 45), last: 0a1b2c tick 12; exit=None lost=False status=working
    the job calls the daemon back (staged, its token) -> {"ok": null}
    stage(run, wait 10) -> {'ok': {'entries': [], 'build': []}}
== the supervisor's log
    supervisor: restarted sandbox (group): 55 -> 151   … credproxy (group): 65 -> 171
    supervisor: restarted web (group): 67 -> 195
== the sandbox daemon's log
    … sandbox service: stops on SIGTERM
    … sandbox service: run 0a1b2c: taken back (process 105)
== the web server's log
    web (real drivers/web/main.py, lab sync) pid=67
    Sandboxes: http://127.0.0.1:18718  (projects: /tmp/lab018/home/.config/claude-sandbox/projects)
    web (real drivers/web/main.py, lab sync) pid=195
    Sandboxes: http://127.0.0.1:18718  (projects: …)
```

**Observations**

- Every criterion holds. The real server's real route answered `200 {"restarting":true,"failed":[]}`
  before its own restart (WEB-280's order: the answer, then itself). The six daemons restarted one after
  the other, then the web server (67 → 195) through the same control socket; the new server started
  from the real `main.py` again and answered `GET /api/state` over the host's loopback.
- The real server ran unchanged under the supervisor as uid 999 with no capabilities, from the image's
  venv and the read-only mounted checkout (its pages from that checkout's `web/dist`).
- The detached self-restart (`ctl.py` in a session of its own) outlived the SIGTERM to the server's
  process group and got the supervisor's answer. Because it is in no program's process group, the
  supervisor answered it after the restart, not before.
- The session and the run's job survived the update and were taken back, as in 013.
- Unchanged from the first run: the real `sync()` alone restarts nothing in a container (it gives up
  without `INVOCATION_ID` and knows only `systemctl --user`). The supervisor branch is the lab's copy.

**Inference**: the real server needs no change but that branch of `sync()`: "under the supervisor (its
control socket is there), ask it to restart the others, then itself, detached and late", the same shape
as its systemd branch. The supervisor needs a restart op on a socket, by process group.

## Verdict

**Confirmed**: the real web UI server, under a supervisor in the host-side container, restarts every
service program and last itself through the supervisor's restart interface on its real update route,
and the running session and job survive and are taken back. This needs a supervisor branch in
`drivers/web/domain/system.py`'s `sync()`, which today restarts nothing outside systemd: the lab ran a
copy of `sync()` with that branch added, the rest of the server being the real one.

## Limits

- `sync()` is a lab copy with the supervisor branch added (its pull and install steps are the real
  function's). The real function has no such branch yet: that is phase 5's code.
- install.sh is a stand-in. The real in-container part (uv sync, web build) is ASM-19's.
- serve-oauth.py with oauth2-proxy beside the server was not run; nor was the server's `--bind` path.
- The delegation service (the orchestrator driver's unit) was not among the programs.
- A daemon that fails to come back was not tested (WEB-238/239's failure reporting).
- The session was started on the sandbox daemon directly, so the web server's `/api/state` lists none
  (it lists the sessions it started); the session's survival is shown through the sandbox daemon.
- The run's job is a stand-in started by the real `jobs.start`. The session runs a shell loop, not an
  agent container.
- Nested sandbox, not a real host.

## Implications for A′

The update keeps sessions alive across a code update in A′ (WEB-36 for code updates), provided that:

- `drivers/web/domain/system.py` gains a supervisor branch (no `INVOCATION_ID`, no `systemctl`);
- the supervisor restarts by process group and can restart its caller after answering it.

That is phase 5 of [migration.md](../../research/docker-stack/migration.md), and its 2–3 day estimate
looks adequate for the restart part.
