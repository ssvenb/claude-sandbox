**Feasibility:** no assumptions

# Docker stack: the host side in containers, the broker alone on the host

Research of 2026-12-20, against commit 075e1c18. Question, constraints and criteria:
[plan.md](plan.md). How this wiki is kept: [../SCHEMA.md](../SCHEMA.md).

## Answer in brief

**It is feasible without touching layer 1**, in one shape: **A′, one host-side container** that
runs every service daemon, the web server, holders and jobs under a light supervisor. It runs as
the user's uid in the host's user namespace (`--userns host`), with **host networking**, with
**every path the services hand the broker mounted at the identical path** (simplest: all of
`$HOME`, `/tmp`, `/run/claude-sandbox`), and with the **code bind-mounted from the checkout**, so
the image holds dependencies only. Root's system unit, written by `install-host.sh`, starts it
(S1). The broker, its socket, its checks and SEC-17 stay as they are.

```mermaid
flowchart LR
  subgraph host["host"]
    broker["Docker broker (L1, root, socket-activated)"]
    unit["root's unit claude-sandbox-host@NAME"]
    cli["claude-sandbox (thin client, system python3)"]
    dockerd["Docker daemon"]
  end
  subgraph hc["host-side container (uid of NAME, host network, same paths)"]
    sup["supervisor"]
    svcs["6 service daemons + delegation"]
    web["web server (+ oauth2-proxy)"]
    hold["holders, run jobs, jobs (own process groups)"]
  end
  agents["agent and VS Code containers"]
  unit -->|"docker run, fixed flags"| dockerd
  dockerd --> hc
  sup --> svcs
  sup --> web
  svcs --> hold
  hold -->|"/run/claude-sandbox/broker.sock"| broker
  broker --> dockerd
  dockerd --> agents
  cli -->|"sessions/daemon.sock"| svcs
  agents -->|"run sockets under $HOME/.local/state"| svcs
  web -->|"127.0.0.1 published ports"| agents
```

**Recommendation: A′ with S1** (confidence medium-high). It rests on 24 assumptions, ASM-01..ASM-24, tested under `lab/` on 2026-12-20 ([../assumptions.md](../assumptions.md)): 22 doable, ASM-08 inconclusive (no real session ran; checkouts outside `$HOME` refused), ASM-23 not doable (only option A's wording; A′ does not rest on it). What the verdicts change: [lab-verdicts.md](lab-verdicts.md). Option A (systemd inside) needs a root PID 1 with a writable cgroup tree (not CAP_SYS_ADMIN, [lab/023](../../lab/023-systemd-pid1/README.md)); that is still a far larger grant than A′'s, so A′ over A stands. Option B (container per service) breaks the process model: pids handed
as JSON numbers, `Popen` of holders and jobs, `/proc` kills. It also needs a new spawner. Details:
[options.md](options.md).

**Trade-offs**: an *image* update re-creates the container and ends every session, while code
updates do not. Restarting the container needs sudo (or an L1 change, S2). There is no security
gain if all of `$HOME` is mounted; the gain is operational: no user systemd, no lingering, and no
uv, Node, oauth2-proxy, openconnect or claude CLI on the host.

**Effort**: about 22–33 working days (revised after the lab verdicts) in 7 phases ([migration.md](migration.md)), plus 3–5 for the
optional broker ops.

**Open decisions** D1–D8 ([decisions.md](decisions.md)): why move (operational, or isolation),
S1 or S2 (the L1 change), what to mount, the ARCHITECTURE.md rewording of rules 15, 17, 31 and 33
(and 28 with S2), the supervisor, the CLI, whether to keep the systemd deployment, and B.

**Blast radius**: about 55 requirement IDs change in substance and about 95 in wording, plus 4–5
rules ([affected-ids.md](affected-ids.md)).

## The eight problems, checked

| # | Page | Verdict on the first read |
|---|---|---|
| 1 | [systemd's work](findings/01-systemd.md) | **Partly wrong**: scopes are systemd's, but the 64 MiB cap (bytes of output, not memory) and the timeouts are the daemon's own. Jobs already run without systemd ([E4](experiments/e4-no-systemd.md)); only SVC-38 is lost, and a supervisor keeps it for daemon restarts ([E6](experiments/e6-holder-survives.md)) |
| 2 | [same paths](findings/02-same-paths.md) | **Confirmed, and wider**: add the checkout (vs-code), `/tmp`, the agent homes and `auth.json`'s files. FD handoffs cross containers fine (SCM_RIGHTS), but **`open_run`'s pid does not** ([E2](experiments/e2-broker-paths.md), [E1](experiments/e1-peercred.md)) |
| 3 | [uid and broker](findings/03-uid-broker.md) | **Confirmed**: works as the user's uid ([E1](experiments/e1-peercred.md), [E2](experiments/e2-broker-paths.md)). Broken by userns-remap (use `--userns host`), Sysbox (use runc), rootless Docker (out of scope) |
| 4 | [who starts it](findings/04-who-starts.md) | **Confirmed**: and the broker *cannot* create it today (bridge or none only). Root's unit (S1) or broker ops (S2) |
| 5 | [networking](findings/05-networking.md) | **Host networking is required** for the web UI's relays to `127.0.0.1` ports ([E3](experiments/e3-loopback.md)). It also keeps the hostname ([E5](experiments/e5-hostname.md)) |
| 6 | [host programs](findings/06-host-programs.md) | **Corrected**: no `gh`, `netbird` or `code` on the host. `openconnect`, `openssl`, `jq`, `hostname`, `oauth2-proxy` and the `claude` CLI are missing from the list |
| 7 | [redesign](findings/07-redesign.md) | The update path, lingering (gone), the environment file (without `PATH`), run.sh (thin client, daemon-side argv), install.sh vs install-host.sh |
| 8 | [blast radius](findings/08-blast-radius.md) | → [affected-ids.md](affected-ids.md) |
| + | [missed problems](findings/09-missed.md) | 14 items, among them the pid in `open_run`, `sys.executable` in argv, the shared `.venv`, and image updates ending sessions |

## Pages

- [plan.md](plan.md): question, decision, constraints, criteria, method
- [options.md](options.md): A vs A′ vs B; supervisor choice
- [migration.md](migration.md): phases and effort
- [decisions.md](decisions.md): what the user must decide
- [affected-ids.md](affected-ids.md): rules, requirements, tests, CI
- [sources.md](sources.md): documentation, project data, experiment limits
- [../assumptions.md](../assumptions.md): the assumptions to prove, ASM-01..ASM-24
- [lab-verdicts.md](lab-verdicts.md): the PoC verdicts of `lab/` (2026-12-20) and what they change
- findings/ [1](findings/01-systemd.md) · [2](findings/02-same-paths.md) · [3](findings/03-uid-broker.md) · [4](findings/04-who-starts.md) · [5](findings/05-networking.md) · [6](findings/06-host-programs.md) · [7](findings/07-redesign.md) · [8](findings/08-blast-radius.md) · [9](findings/09-missed.md)
- experiments/ [E1 SO_PEERCRED](experiments/e1-peercred.md) · [E2 broker paths](experiments/e2-broker-paths.md) · [E3 loopback](experiments/e3-loopback.md) · [E4 no systemd](experiments/e4-no-systemd.md) · [E5 hostname](experiments/e5-hostname.md) · [E6 holder survives](experiments/e6-holder-survives.md)
