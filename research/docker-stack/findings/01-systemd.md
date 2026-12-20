**Feasibility:** doable

# 1. What systemd does today, and what replaces it in containers

Code at commit 075e1c18.

## The claim checked

The claim: "Jobs and holders each run in their own systemd user scope (jobs.py: systemd-run --user
--scope, systemctl kill, the 64 MiB limit and timeouts), so restarting a service daemon ends no
session."

**Partly wrong.** The scopes and the restart guarantee are right. The limits are not systemd's.

| What | Who enforces it | Evidence |
|---|---|---|
| A job or holder outlives its daemon's unit stop or restart (SVC-38, rule 17) | **systemd**: `systemd-run --user --scope --collect` puts the process in a transient scope outside the daemon's unit, so the unit's control-group kill misses it | `src/services/interface/server/jobs.py:55-73` (`scopes()`), `:149-159`; `src/services/sandbox/host/sessions.py:177-195` (`holder_scope`) |
| The timeout (SVC-42) | **the daemon itself**: its reader thread and `kill()`, which walks `/proc` for the job's process group, session and descendants and SIGKILLs them | `jobs.py:76-117`, `:177`, `:204-210` |
| The 64 MiB cap (SVC-43) | **the daemon itself**: it caps bytes of answer or stderr, not memory (`LIMIT = 64 * 1024 * 1024  # bytes of answer, or of standard error`) | `jobs.py:33`, `:188`, `:341`, `:377` |
| `systemctl --user kill <scope>` | systemd, but only as a last sweep after the `/proc` kill | `jobs.py:111-117` |
| Each job in a session of its own (SVC-41) | the kernel (`start_new_session=True`) | `jobs.py:159`, `:250`, `:301` |
| The daemons start at boot and while logged out (SVC-03, SVC-04) | systemd user units (`WantedBy=default.target`, `Restart=on-failure`) plus lingering (`loginctl`) | `src/interfaces/driver/host/installer.py:360`, `:515-524` |
| A crashed daemon restarts | systemd (`Restart=on-failure`, `RestartSec=5`) | `installer.py:360` |
| A client that gets no answer names the unit (SVC-08) | the client half's message text only | SVC-08 |
| The update (WEB-64, WEB-236..239, WEB-280) | `systemctl --user restart <unit>`, and its own unit found from `/proc/self/cgroup` | `drivers/web/domain/system.py:56-104`; `installer.py:386` |
| Logs | the journal: `<N>` prefixes while `JOURNAL_STREAM` is set (LOG-09), `journalctl --user -u …` in messages (TOK-17, LOG-04) | LOG-09 |
| The environment (rule 15) | **not systemd**: each daemon reads `~/.config/claude-sandbox/environment` itself, and "systemd never reads it" | rule 15; INST-90, INST-95 |

**Fact** ([E4](../experiments/e4-no-systemd.md)): in a container without systemd, `jobs.scopes()`
returns `None`, and jobs still run, answer, and are killed at their timeout. The code already falls
back: "None where it does not (a container, CI without a user manager)" (`jobs.py:57`). What is lost
is SVC-38 alone, and `sessions.py:171` warns about exactly that: "sessions get no systemd scope of
their own: a restart of this unit stops them all".

**Fact** ([E6](../experiments/e6-holder-survives.md)): inside one container with an init
(`docker --init`), a process started with `start_new_session=True` survives the kill of its
parent's whole process group and is reparented to the init. So a supervisor in the same container
that kills only the daemon's process group keeps SVC-38 for **daemon restarts**. A `docker stop`
or re-creation of that container still ends every holder and job in it.

So the guarantee that needs a home is: **a daemon may restart without ending the processes it
started.** In a container that becomes:

- **Same container, supervisor kills the process group only** (s6, supervisord with
  `stopasgroup` and `killasgroup` but not cgroup-wide, or a small Python supervisor). This holds
  for daemon restarts (E6). It does not hold for container restarts. Confidence: high.
- **Another container that does not restart with the daemon** (option B's runner). It needs a way
  to *start* a process there. Today's `subprocess.Popen` cannot cross a container boundary, so it
  needs a spawner daemon (a small systemd-run of our own), or `docker exec` through the broker. The
  broker refuses that today: it execs only into containers it created for the caller
  (`sandbox.exec`, OWNER label, `src/broker/broker.py` docstring). Confidence: high.

## Options A and B (details in [options.md](../options.md))

**(A) One container running systemd with today's units.** systemd as PID 1 needs, per systemd's
container interface, a writable cgroup subtree with delegation, `/sys` read-only, a private
`/dev` tmpfs, and it recommends keeping CAP_SYS_ADMIN and CAP_MKNOD; a user manager needs logind,
which mounts `XDG_RUNTIME_DIR` as tmpfs and needs CAP_SYS_ADMIN (systemd.io/CONTAINER_INTERFACE,
accessed 2026-12-20). Docker has no first-class support for this (it is Podman's
`--systemd=always`). **Fact** ([lab/023](../../../lab/023-systemd-pid1/README.md), refuting ASM-23 as worded): systemd does not boot under `--user <uid> --cap-drop ALL`, and does boot as **root** with Docker's default capabilities (no CAP_SYS_ADMIN; logind falls back to a plain runtime dir) given a **writable cgroup tree** (the host's, read-write, `--cgroupns host`). So the container would run root as PID 1 with a
writable cgroup tree. That is a much larger grant than "the user's uid, no capabilities", and next to
the broker it is the root-equivalent piece the project deliberately avoids (SEC-17). Its gain is
small, because the units would be re-registered inside the container anyway. Not recommended.

**(A′) One container, a light supervisor, today's code.** Every daemon, the web server, holders
and jobs share one PID namespace. The supervisor restarts a daemon by killing its process group,
and holders and jobs live on (E6). This keeps the process model (`Popen`, `/proc` liveness, SCM_RIGHTS)
untouched. Recommended (see [options.md](../options.md)).

**(B) One container per service under compose, holders and jobs elsewhere.** This breaks:
`Popen` of holders and jobs (a spawner or a broker op is needed); `/proc/<pid>` liveness of a run
(SVC-34, SVC-37) unless every container shares one PID namespace (`pid: service:<runner>` or
`pid: host`), see [problem 2](02-same-paths.md#pids); and `/proc`-based kill and sweep (SVC-42,
POLL-36), same condition. Its gain: per-service restart and resource limits, which the supervisor
in A′ gives at process level anyway.

## Requirements touched

- A′: SVC-03, SVC-04 (lingering goes), SVC-05, SVC-06, SVC-08 (the message names the supervisor's
  program, not a unit), SVC-38 (reworded: "outside its process group" instead of "in a systemd
  scope", and an explicit exception for re-creating the container), SVC-52, SBX-07, POLL-01,
  ORC-58, ORC-63, ORC-76, INST-68..75, INST-142, TOK-17, LOG-04, LOG-09, WEB-236..239, WEB-280,
  rules 17 and 33.
- A: the same IDs except SVC-38's wording, plus SEC-17's spirit (a root container with a writable cgroup tree).
- B: everything A′ touches, plus SVC-34, SVC-37, SVC-41, SVC-42, POLL-36 and rule 35 (where a job
  runs), and a new requirement set for the spawner.

Full list: [affected-ids.md](../affected-ids.md).

## Assumptions to prove

Each is a row of [assumptions.md](../../assumptions.md), with the full wording there. E1–E6 ran in this research's nested sandbox (Docker inside a user namespace), not on a real host and not as `lab/` experiments, so they did not decide the rows. The `lab/` experiments of 2026-12-20 did (ORC-263); their verdicts are in [assumptions.md](../../assumptions.md) and folded in on [lab-verdicts](../lab-verdicts.md).

- **ASM-12**: the job runner works in a container without systemd. [E4](../experiments/e4-no-systemd.md) already settles it: `jobs.scopes()` returned `None`, a job answered, and a job past its timeout was killed. **Lab verdict:** confirmed → doable, [lab/012-jobs-no-systemd](../../../lab/012-jobs-no-systemd/README.md) (2026-12-20).
- **ASM-13**: a holder and a run job of the real sandbox daemon survive a supervisor's restart of that daemon (process group only, no systemd), and the restarted daemon takes the run back. [E6](../experiments/e6-holder-survives.md) settles only the kernel part, with a stand-in: a `sleep` started with `start_new_session=True` survived the kill of its parent's process group and was reparented to the init. It ran no real daemon, holder or supervisor, and no take-back (SVC-37). **Lab verdict:** confirmed → doable, [lab/013-holder-survives-restart](../../../lab/013-holder-survives-restart/README.md) (2026-12-20).
