**Feasibility:** not doable

# Options compared

Criteria from [plan.md](plan.md), in order: security, behaviour kept, blast radius, effort and
risk, operability. "Fact" marks what code, documentation or experiments show. The rest is
inference.

## The candidates

- **A: one container running systemd** (PID 1, a user manager inside), today's units registered
  in it.
- **A′: one container, a light supervisor** (s6-overlay or supervisord, or a ~150-line Python
  supervisor of our own under `--init`). The 6 service daemons, the delegation service, the web
  server (or serve-oauth.py with oauth2-proxy), holders and jobs all run in it, as the user's uid,
  with host networking and same-path mounts. **The code is bind-mounted from the checkout; the
  image holds only dependencies.**
- **B: compose, one container per service**, plus a runner container (or a container per job
  through the broker) for holders and jobs.
- (Mentioned, not pursued: **the status quo** with only the *dependencies* containerised, e.g.
  the units run `docker exec` into a tools container. That needs the docker group or broker ops
  for exec, and gains nothing over A′.)

## Comparison

| Criterion | A (systemd inside) | **A′ (supervisor inside)** | B (compose per service) |
|---|---|---|---|
| Privileges of the host-side container | **root** PID 1 (Docker's default capabilities; CAP_SYS_ADMIN is *not* required, [lab/023](../../lab/023-systemd-pid1/README.md)) and a **writable cgroup tree** (in the lab, the host's whole tree read-write with `--cgroupns host`); it never boots under `--user`. Docker has no first-class support for it | **user's uid, `--userns host`, `--cap-drop ALL`, `no-new-privileges`**, all four fixed ([lab/014](../../lab/014-userns-remap-unit/README.md), [lab/016](../../lab/016-setuid-capdrop/README.md)) | user's uid, same as A′ |
| Daemon restart keeps sessions (SVC-38) | yes (scopes, as today) | **yes** (own session and process group, [E6](experiments/e6-holder-survives.md)) | only if holders and jobs live in a runner that does not restart; needs a **new spawner** |
| Container re-creation (image update) keeps sessions | no | no | no for the runner; yes for the other services |
| Process model (`Popen`, `/proc` liveness, `/proc` kill, SCM_RIGHTS) | unchanged | **unchanged** | `Popen` across containers impossible; `/proc` needs `pid: service:` / `host` everywhere ([E1](experiments/e1-peercred.md)) |
| Same-path mounts ([2](findings/02-same-paths.md)) | needed | needed | needed, in every container |
| Broker access ([3](findings/03-uid-broker.md)) | as root inside it would be **refused** (E2 g), so it must drop to the uid | works ([E2](experiments/e2-broker-paths.md)) | works |
| Host networking ([5](findings/05-networking.md)) | needed | needed | needed for web, simplest for all |
| Who starts it ([4](findings/04-who-starts.md)) | root's unit | root's unit (S1) or broker ops (S2) | root's unit running **compose**, with a root-owned compose file |
| Code changes in src/ | small (units inside) | **small–medium**: scope abstraction, daemon-side argv, venv path, supervisor restart in the web UI's update, thin run.sh | **large**: a spawner service (new L3 piece or L1 op), shared-PID wiring, per-service images or entry points |
| Rules and IDs touched ([affected-ids](affected-ids.md)) | as A′, plus security wording for a root container | ~55 substance + ~95 wording | A′'s plus rule 35, SVC-34/37/41/42, POLL-36/38, SBX-04/05, a new spawner section |
| Rough effort | 15–25 days, risky (systemd-in-Docker quirks) | **21–31 days** (phases 1–6, without phase 0; was 19–29 before the lab verdicts) | 30–45 days |
| Operability | journald inside, `systemctl` inside (familiar) | one `docker logs` stream (the supervisor prefixes lines per program) or log files; one restart command | per-service logs and restarts; more moving parts |

## Recommendation: A′

**Choose A′** (confidence: medium-high).

- It keeps the process model the code is built on (child processes, `/proc` liveness and kill,
  SCM_RIGHTS, a shared PID namespace) without new mechanisms. Every hard problem of B (pid
  numbers in JSON, `Popen` across containers) disappears.
- It meets SVC-38 for daemon restarts (E6) with an unprivileged container, which A cannot do.
- It keeps updates of *code* session-preserving, because the checkout is mounted and the
  supervisor restarts programs as `systemctl --user restart` does today.
- The broker, SEC-17 and layer 1 stay exactly as they are with S1 (root's unit).

**Trade-offs to accept:**

- **An image update ends every session.** It is rare if the image holds dependencies only, but
  the web UI must warn first (a new requirement).
- Restarting the container needs root with S1, or an L1 change with S2.
- No security gain over today if all of `$HOME` is mounted ([decision D1, D3](decisions.md)). The
  gains are operational: no user systemd, no lingering, no uv, Node, oauth2-proxy, openconnect or
  claude CLI on the host.
- Same-path coupling: the container is not portable to another user or host without its paths.
  That is inherent to the broker's design and the same for B.

**When B would win:** if per-service resource limits or independent images per service become
requirements, or if the services must survive a crash of the web UI's process tree in isolation.
None is a requirement today.

## Supervisor choice for A′

| Option | Last release | Activity | Licence | Fit |
|---|---|---|---|---|
| s6-overlay (just-containers/s6-overlay) | v3.2.3.2, 2026-07-16 | pushed 2026-11-07; 9 open issues | ISC (`COPYING`) | Built for containers; process supervision with readiness; `s6-svc -r` restart; signals per service. Adds a non-Python tool to the image |
| supervisord (Supervisor/supervisor) | 4.3.0 (tag; no GitHub release) | last commit 2025-12-21; 188 open issues | BSD-style (repo `LICENSES.txt`) | Python, well known; `stopasgroup`/`killasgroup` give the process-group kill; slower moving |
| own Python supervisor under `--init` (tini) | — | — | the project's | Fits rule 32 ("the host is Python"), reads `service.json`/`driver.json` directly (rule 4), ~150–250 lines plus tests; restart over a unix socket the web UI calls |

GitHub data accessed 2026-12-20 (`gh api repos/<repo>`). **Inference**: an own Python
supervisor fits the project's rules best (Python host, manifests as the single source, no new
config language). s6-overlay is the robust off-the-shelf fallback. This is decision D5.

Docker Engine (moby) is at docker-v29.10.2 (2026-12-10) and Compose at v5.8.1 (2026-11-27),
both Apache-2.0 and active (GitHub, accessed 2026-12-20). A′ with S1 needs only `docker run`, not
Compose.

## Assumptions to prove

Each is a row of [assumptions.md](../assumptions.md), with the full wording there. E1–E6 ran in this research's nested sandbox (Docker inside a user namespace), not on a real host and not as `lab/` experiments, so they did not decide the rows. The `lab/` experiments of 2026-12-20 did (ORC-263); their verdicts are in [assumptions.md](../assumptions.md) and folded in on [lab-verdicts](lab-verdicts.md).

- **ASM-23**: systemd as PID 1 (option A) needs root with CAP_SYS_ADMIN and a writable cgroup, and does not boot unprivileged. Not tested: it rests on systemd's container interface (systemd.io/CONTAINER_INTERFACE). **Lab verdict:** refuted → not doable, [lab/023-systemd-pid1](../../lab/023-systemd-pid1/README.md) (2026-12-20).
