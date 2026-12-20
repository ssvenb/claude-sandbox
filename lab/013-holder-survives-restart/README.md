---
tests: [ASM-13]
verdict: confirmed
---

# 013: a holder and a run's job outlive a supervisor's restart of the real sandbox daemon

Rebuilds and extends the wiki's [E6](../../research/docker-stack/experiments/e6-holder-survives.md).
E6 used a stand-in (`sleep` under a `python3 -c` "daemon"). This experiment runs the **real** sandbox
service daemon (`src/services/sandbox/host/daemon.py`), its real holder (`holder.py`) and its real job
start (`jobs.start`), under a small supervisor of our own. It also checks the take-back (SVC-37).

## Assumption

> In one container under `--init` without systemd, a holder and a run job started by the real sandbox service daemon survive a restart of that daemon by a plain supervisor that signals only the daemon's process group, and the restarted daemon takes the run back (SVC-37).

## Source

[research/docker-stack/findings/01-systemd.md](../../research/docker-stack/findings/01-systemd.md),
row ASM-13 of [research/assumptions.md](../../research/assumptions.md).

## Hypothesis

With the daemon in a process group of its own under a supervisor, and holders and jobs started by the
daemon in sessions of their own (`start_new_session=True`, which the code already does when
`jobs.scopes()` is `None`), a SIGTERM to the daemon's process group ends the daemon alone. The holder,
the session's process and the run's job live on, reparented to the init (`docker-init`, tini). The
next daemon then finds the session (running, its output still flowing) and the open run, and accepts
the job's own call with its token. It fails if any of the three processes dies, if the session shows
as ended or lost, if the run is not taken back, or if the new daemon refuses the job.

The alternative, which should lose: a restart that signals the daemon **and every process under it**
(what a control-group kill does to a unit with no scopes). It should end the holder and the job of a
run the daemon started, so the session ends.

## Criteria

- **Confirmed**: after the process-group restart, the holder, its process and the job are the same
  processes (pid and start time) and alive. The session is `working`, not `exit`/`lost`, and its output
  has grown. The daemon logs `run …: taken back`, `stage` answers for the run, and the job's `staged`
  call, signed with its token, is accepted (`{"ok": null}`), after which `stage` returns the spec.
- **Refuted**: any of these fails.

## Timebox

1.5 hours. Took about 1.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic, commit 5bfd281b.
- Image `python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534`
  (Python 3.13.18) via `Dockerfile`. The sandbox daemon needs Python's standard library alone. There is
  no git in the image, so the daemon logs `version unknown` (LOG-20). The real image would carry git.
- Container flags: `--user 999:1000 --userns host --network host --init --cap-drop ALL
  --security-opt no-new-privileges`, with `/tmp` at `/tmp` and the checkout read-only at its own path.
  The lab's HOME is `/tmp/lab013/home`, under the same-path `/tmp` mount, and holds what install.sh
  would write: the environment file (`PATH` only) and the service key.
- `supervisor.py` (about 130 lines, ours) starts each program in its own session and process group,
  restarts one that exits unasked, and takes `restart NAME group|tree` on a unix control socket.
  `ctl.py` is its client. `job.py` stands in for the driver interface's job command: the daemon starts
  it as `job.py stage RUN PID` with the run's env and its token. `scenario.py` speaks the service
  interface's wire to the daemon as the driver does.
- This sandbox is itself a container in a user namespace (uid 0 → 100000, 65536 ids) with its own
  dockerd. The user is `node`, uid 999, gid 1000.

## How to run

`./run.sh` (needs Docker). It writes `results/run.log`.

## Results

[results/run.log](results/run.log), abridged:

```text
== (1) run A: a terminal session and a run's job, through the real daemon
    holder pid=66, its process pid=67, the run's job pid=73, the run's process pid=71, printed 45 bytes
    pid=53    ppid=52    pgid=53    sid=53    /usr/local/bin/python3 -I …/src/services/sandbox/host/daemon.py
    pid=66    ppid=53    pgid=66    sid=66    /usr/local/bin/python3 …/src/services/sandbox/host/holder.py …/sessions/603f092e --pty 24x80 -- sh -
    pid=73    ppid=53    pgid=73    sid=73    python3 -I /tmp/lab013/job.py stage 0a1b2c 71
== (2) the supervisor restarts the daemon: SIGTERM to its process group only (A')
    supervisor -> {"name": "sandbox", "old": 53, "new": 88}
    holder  pid=66   the same process alive: True; its parent: 1
    process pid=67   the same process alive: True; its parent: 66
    job     pid=73   the same process alive: True; its parent: 1
    snapshot -> printed 120 bytes (was 45), last: 0a1b2c tick 8; exit=None lost=False status=working
    stage(run, wait 1) -> {'ok': None}
    the job calls the daemon back (staged, its token) -> {"ok": null}
    stage(run, wait 10) -> {'ok': {'entries': [], 'build': []}}
== (3) run B, started by the restarted daemon; then the alternative: … every process under it …
  run 1b2c3d:
    holder  pid=125  the same process alive: False
    job     pid=132  the same process alive: False
    snapshot -> … exit=-1 lost=False status=None
  run 0a1b2c:   (already reparented to the init: out of the tree, so untouched)
    holder  pid=66   the same process alive: True; its parent: 1
    snapshot -> printed 327 bytes (was 45), last: 0a1b2c tick 21; exit=None lost=False status=working
== (4) the container itself restarted (docker restart: what an image update's re-creation does too)
    list -> [{… '0a1b2c', 'status': None, 'exit': -1, 'lost': True}, {… '1b2c3d', … 'exit': -1, 'lost': False}]
    holder  pid=66   the same process alive: False
    stage(run, wait 1) -> {'error': {'kind': 'not_found', 'message': 'stage: run 0a1b2c is not open on the sandbox service'}}
== the daemon's log
    … run 0a1b2c: opened (process 71)
    … stops on SIGTERM
    … run 0a1b2c: taken back (process 71)
```

**Observations**

- (2) After a SIGTERM to the daemon's process group, the holder, its terminal's process and the run's
  job are the same processes as before. The holder and the job are reparented to pid 1
  (`docker-init`). The new daemon (pid 88) logs `run 0a1b2c: taken back (process 71)`, lists the
  session as `working`, and its snapshot keeps growing (45 → 120 bytes), so it reattached to the
  holder's socket. The job's own `staged` call, signed with the run's agent token, is accepted, and
  `stage` then returns the spec.
- (3) The alternative, a kill of the daemon and all its descendants, ends the holder and the job of
  run B, which the restarted daemon had started, and their session ends (`exit -1`). Run A's
  processes had already been reparented to pid 1 by restart (2), so the tree kill no longer reached
  them.
- (4) `docker restart` ends every process of the container. The next daemon marks the running session
  `lost` and closes the run.
- Seen on the way: in (3), `stage(run B, wait 1)` answered `{'ok': None}` although B's job was dead.
  `_waited` checks the job only between 1 s waits, so a 1 s wait never looks. That is a timing detail
  of `stage`, not of the container.

**Inference**: the supervisor's restart semantics decide SVC-38, not systemd. "Signal the process
group only" keeps sessions and jobs, as `systemctl restart` with scopes does today. Any supervisor
that kills a whole tree or cgroup does not: s6 and a plain own supervisor signal the process (group),
which is fine. supervisord needs `stopasgroup`, and **not** `killasgroup` across sessions, which it
does not do anyway.

## Verdict

**Confirmed.**

## Limits

- The run's job is a stand-in (`job.py`), not the driver interface's real `views.py job` with plugins.
  It was started by the real `jobs.start` and called back through the real wire with the real token.
- The session runs a shell loop, not an agent container, so no broker or `docker` client is involved.
  The run's process is a `sleep`, not run.sh's `__main__`.
- Only the sandbox daemon was supervised. The other five daemons and the delegation service hold no
  sessions, but were not run.
- Nested sandbox, not a real host.

## Implications for A′

SVC-38 holds in A′ for **daemon** restarts, without systemd, with the code as it is (the `start_new_session`
fallback already exists). The supervisor must restart a program by signalling its **process group**,
never a tree or cgroup. A restart or re-creation of the container itself ends every session, and the
next daemon reports them `lost` (confirmed in (4), the trade-off the wiki names for image updates).
SVC-38's rewording ("outside its process group" instead of "in a systemd scope") matches the
observed behaviour.
