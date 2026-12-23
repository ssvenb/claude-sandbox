**Feasibility:** not doable

> **Flag**: `not doable` because ASM-34 is refuted as stated (lab/034): today's `jobs.run`, moved
> unchanged into a job container, lets a double-forked escapee outlive a job's timeout. The executor
> design stands with a **sweep** ([below](#where-jobs-run-the-tasks-every-service-also-starts-jobs)).
> ASM-32 and ASM-33 are `doable`.

# 4. Per-run containers, jobs and the spawner

Code at commit e6cb91fc. Builds on lab/006 (ASM-06: SCM_RIGHTS crosses containers, confirmed),
lab/007 (ASM-07: a pid as a JSON number does not cross PID namespaces, confirmed), lab/012 and
lab/013 (jobs and holders without systemd, confirmed), and lab/005 (ASM-05: a unix socket in a
mounted directory is reached from another container, confirmed).

## What crosses a process boundary today

| Handoff | Today | In separate containers |
|---|---|---|
| a session's process under its **holder**; the sandbox daemon talks to the holder over `DIR/sock` and reads `DIR/out` | `Popen(holder.py DIR -- argv)` in a systemd scope (`src/services/sandbox/host/sessions.py:182-195`; `holder.py:1-15`) | the holder runs in the **run's container**. `DIR` (the session's folder, the sandbox service's own) is mounted at the same path into both containers, so `DIR/sock` is reached across them (ASM-05). Internal to the sandbox service, not an access-control boundary |
| `open_run`'s **pid**: a run's state lives while its process runs (SVC-34), and is taken back on restart if it still runs (SVC-37), checked in `/proc/<pid>/stat` | `os.getpid()` of the run's process (`src/interfaces/driver/host/stages.py:175` and the other `open_run` callers) | **breaks** (ASM-07). Replace the pid with the **run container's id**, checked through the broker (`sandbox.inspect`) or a held connection (ASM-33) |
| `pass_socket` (SBX-06): a listening unix socket the sandbox service makes, mounted read-only in the agent container, **its descriptor handed** to the hook (SCM_RIGHTS, `wire.py:114-144`), which hands it to the gcp-vm broker (`pass_fds`) | the run job and the sandbox daemon | SCM_RIGHTS crosses containers (ASM-06), but **only over a unix socket**. On a TCP wire it cannot. In the network design the gcp-vm broker's container **listens on the run's box network** instead, and the agent reaches it by name. SBX-06, SEC-82 and VM-101 change |
| `token_fd()`: the plugin's token on an inherited descriptor (SVC-32) | the run job → the gcp-vm broker | not needed without tokens ([03](03-identity.md)). With tokens, it stays an inherited descriptor (parent and child in one container) or an env value of the broker's container |
| the run job's hooks ↔ the sandbox service's run spec | the wire | the wire, over the run's hooks network |
| jobs (mints, providers, polling calls): `jobs.run(argv, env, token, timeout)` reads the job's stdout and stderr through **pipes**, kills it and its processes past the timeout or 64 MiB (SVC-42, SVC-43) | `src/services/interface/server/jobs.py:1-15` | the job runner needs to be the job's **parent** (pipes, process-group kill). See "Where jobs run" |

## The run's containers

The user's design: "each run's processes get a container of their own". **Recommendation** (two
containers, not three):

| Container | Holds | Networks | Why apart |
|---|---|---|---|
| `run-<R>` (core code only) | the holder, and under it the run's own process (`runs.command()`): `open_run` on each service, the image build and the agent container's start, all through the sandbox service | the services' **driver** networks (it calls `open_run`, a driver op) | it is the driver of its own run. No plugin code may share it (C5 in [03](03-identity.md)) |
| `job-<R>` (plugin and agent code) | the run job (every hook of the run, rule 35), its subprocesses (openconnect, openssl, mint.py) and **the run's job executor** (below) | run R's **hooks** network, and `egress` for outbound traffic only (mints reach GitHub, say; no listener of its own is bound there, C4) | plugin code is run R's principal and nothing more |

Splitting the holder from the run's process would need a pipe or a terminal across containers.
**Inference** (high): it gains nothing, because both are core code of one principal.

Plugin processes of the run (the gcp-vm broker) get a container of their own, `plugin-<name>-<R>`,
on run R's hooks network (as its client) and box network (as the agent's server). The run job asks
for it through a new sandbox-service op (a kernel mechanism every plugin may use, rule 3), not with
`Popen`.

**SVC-38 holds by construction.** None of these containers is part of the compose project, and
re-creating a service's container does not touch them. The restarted service takes its runs back
(SVC-37) **and connects itself to each open run's networks again** (a re-created container keeps
only the networks compose gives it). That is ASM-32, `doable` ([lab/032](../../../lab/032-run-outlives-recreate/README.md)):
the run container and its network outlived `up -d --force-recreate`, the new service reconnected and
took the run back, and the alias moved with it. The run could not reach its service for **about
3.5 s**, mostly the holder's DNS wait, so run-side clients retry.

**Liveness by container id** (ASM-33, `doable`, [lab/033](../../../lab/033-liveness-by-container-id/README.md)):
a connection the run holds open shows its container's end within 0.03 s of a kill or removal, and a
poll within one interval plus about 0.1 s. The held connection is the main signal (no broker call per
run per interval); a **5 s poll** through `sandbox.inspect` serves the take-back at start (SVC-37) and
a hung or paused container, which a held connection does not notice.

**What ends sessions**: removing the run's container. A Docker daemon restart without
`live-restore` stops every container, the agent containers included, so that is no change from
today.

## Where jobs run (the task's "every service also starts jobs")

Jobs need two things: a parent that reads their pipes and kills them (SVC-42, SVC-43), and a place
on the right network, because a job calls services as its plugin (C5). Options:

| Option | How | Cost | Verdict |
|---|---|---|---|
| J1. In the service's own container, as today | `jobs.run` unchanged | none | **breaks C5**: the credentials container is on every run's hooks network, so a mint for run R could call as run S |
| J2. A container per job, through the broker | the broker creates, starts, waits for and removes one container per mint, provider, action or catalog | ~0.5 s per job before Python starts ([N5](../experiments/n1-networks.md#n5-how-many-networks-and-how-fast)); a credproxy provider's 30 s budget (CPX-04) is fine, but every click on an action pays it; heavy broker traffic | possible, slow |
| **J3. A job executor per principal** | a small process that runs today's `jobs.run` and answers "run this job" requests from the services: **in `job-<R>`** for run R's jobs (mints, token providers, credproxy providers of run R), and **one static `jobs` container** for plugin and agent code without a run on the `runless` network: polling catalogs, sources' workers and actions, view token providers, and the code the drivers run today (status commands, an agent's sign-in, `models`, `suggest`, `after_sign_in` and `forget_run` hooks: [01](01-inventory.md#plugin-and-agent-code-the-drivers-run-today)) | one more listener and op, `jobs.run` moved behind it; no per-job container start | **recommended** |

With J3 the services keep their timeouts and limits: the executor is the job's parent, and the
service waits for the answer with the same timeout. The executor's listener is on the hooks
network of its run (or the `runless` network), so only the services there can ask it.
**Inference** (medium): a service that asks run R's executor to run a mint "as plugin P" is the
service's own decision, as today. The executor needs no identity of the service, because only
services are on that network besides the run's own code. The run's own code may also ask its
executor, which only gives it what the run job could already do itself.

**What lab/034 showed** (ASM-34, `not doable` as stated, [lab/034](../../../lab/034-job-executor-container/README.md)):
the executor adds about **1 ms** a job (median; +1.4 ms p95) against the 0.3 s bound, and the 64 MiB
limits and the kill of the job's group, session and descendants hold. But a **double-forked
`setsid` escapee survives** the timeout kill: `jobs.kill()` finds descendants, the group and the
session, and the escapee is none of them. On today's host the job's systemd user scope catches it; a
container has no scope (`scopes: None`). So, to keep SVC-42 ("every process it started"):

- **The executor sweeps its container whenever no job runs** (variant b: it killed the escapee and
  left only the executor). Both executors do this.
- A long-running job (a run job, a `Worker`) keeps other jobs' escapees alive until it ends, because
  the sweep waits for an idle moment. Where that matters, such a job gets **a job container of its
  own**. A cgroup per job (exact, but needing delegation) was not tried.
- For `job-<R>` the run's end, which removes the container, is a backstop. **The static `jobs`
  executor has none**, so it needs the sweep.
- Escapees keep the job container's networks only (`hooks-<R>`, `runless`, `egress`), so C5 holds
  while they live. The executor runs as the same uid as its jobs, so a job could kill it, as it could
  kill its service today (SVC-33's guardrail, unchanged).

## The spawner: who creates these containers

The sandbox service, through layer 2, through **new broker ops** ([../design.md](../design.md#broker-ops)):
`stack.run` (a container of the stack's image in a fixed shape: the user's uid, `--cap-drop
ALL`, `no-new-privileges`, `--init`, same-path mounts only through `Sources.open`, and only the
caller's own networks), plus the network ops. No service gets the docker group, and no container
gets the broker's socket but those whose code calls layer 2: the sandbox service, and the run's
container, whose process builds the image and starts the agent container through layer 2, as the
user's design says (`sandbox.py`, ARCHITECTURE "The sandbox service").

## Assumptions to prove

Rows of [../../assumptions.md](../../assumptions.md).

- **ASM-32**, `doable` (lab/032): a run's container made through the broker outlives the re-creation of the sandbox service's container by compose, and the new sandbox service takes the run back and connects itself to its networks again.
- **ASM-33**, `doable` (lab/033): a service notices within 10 s that a run's container has ended, by its container id, without a pid.
- **ASM-34**, `not doable` (lab/034, the escapee; the rest held): a job executor in a run's job container runs a service's job with today's timeout and 64 MiB limits, killing every process the job started, and answers within 0.3 s of a job started in the service's own container.
