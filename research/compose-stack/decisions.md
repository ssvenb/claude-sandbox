**Feasibility:** no assumptions

# Open decisions for the user

Each needs the user's word before any spec or code changes. Each has a recommendation. Updated
2026-12-20 with the PoC engineer's verdicts on ASM-25..38 ([results.md](results.md)): D2, D4, D10 and
D12 changed, D13 and D14 are new, and **S1** is an open step for the user, not a decision.

**Open step S1, the user's: run the four real-host experiments.** ASM-25, ASM-29, ASM-37 and ASM-38
were shown only in stand-in hosts and are `inconclusive`. On a real host with Docker Engine ≥ 28, as
root: `cd lab/025-isolated-host-out && sudo ./host-run.sh`; `sudo modprobe br_netfilter` then
`cd lab/029-icc-off-egress && sudo ./host-run.sh`; `cd lab/037-ipv6-default-on && sudo
I_MAY_RESTART_DOCKER=1 ./host-run.sh` (restarts Docker twice); `cd lab/038-egress-host-rule && sudo
RESTART_DOCKER=1 ./host-run.sh` (restarts Docker once). 025, 037 and 038 on each firewall backend in
use. Details and the rule each prints: [results.md](results.md#the-real-host-runs-an-open-step-for-the-user).
Each writes `results/host-run.log` for a PoC engineer's verdict. D2's switch to N waits for them.

| # | Decision | Options | Recommendation |
|---|---|---|---|
| **D1** | **The goal**: isolation between services, runs and plugin code, or only operational simplicity? | isolation → this design / operational only → A′ | If isolation is wanted, **this design**. A′ gives none, at less than half the cost ([options.md](options.md#comparison-with-a)) |
| **D2** | **Access control** | N: networks only, names claimed / T: networks for reachability, tokens for identity | **T first, N once ASM-25, ASM-29, ASM-37 and ASM-38 are `doable` on a real host** (S1; [migration.md](migration.md)). Between containers the condition is now shown (ASM-26, -27, -30); ASM-28's refutation only restates C4 as "by ingress device alone", which costs no identity. If ASM-25 or ASM-37 fails on a real host, stay with T. The plugin names N cannot express are a guardrail today (SVC-33) |
| **D3** | **Who runs compose** | R1 root's unit / R2 broker ops / R1 + `stack.restart` / R3 broker creates every container | **R1 + `stack.restart`**: start-up stays root's, and updates need no sudo ([05](findings/05-who-runs-compose.md)) |
| **D4** | **Run networks' addresses** | the broker's own range of `/28`s (default `10.213.0.0/16`) / `default-address-pools` in `daemon.json` | **The broker's range**: Docker's global configuration stays untouched, and the broker checks it. lab/031 showed 300 such `/28`s with the default pools untouched. Pick a range clear of the user's LAN and VPN routes |
| **D5** | **What job containers mount** | exactly the files the run's resolved configuration names (read-only) / a broad read-only `$HOME` | **The resolved list**. It is narrower and checkable. lab/008 shows the sweep alone is not proof |
| **D6** | **The web UI's loopback port has no login** (every local user can start sandboxes as the user: `drivers/web/main.py:18,87`). A pre-existing gap that networks neither open nor close | leave as today / a per-user secret in the URL or a cookie, also on loopback | Out of this research's scope. Worth a requirement of its own if other users share the host |
| **D7** | **Demos of terminal runs** (DEV-59: `127.0.0.1:<port>` for a run started from a terminal) | only through the web UI's relay / keep `127.0.0.1` publishing for terminal runs | **The web UI's relay**: published ports are open to every local user |
| **D8** | **"Drivers use L5 only"** vs the orchestrator driver hosting the delegation service (`drivers/orchestrator/main.py:558,630`), and plugin processes calling Docker directly (`vscode.py`, `changes.py`) | move delegation fully into `src/services/delegation` / allow a driver to host an L3 service; sandbox-service ops for the plugins' Docker needs | **Move delegation into L3**, and give the sandbox service the two ops. This is what the layering asks |
| **D9** | **A run's processes**: two containers (`run-<R>`: holder and run process; `job-<R>`: the run job) or three (the holder apart) | two / three | **Two**: holder and run process are one principal joined by a pipe or a terminal ([04](findings/04-processes.md#the-runs-containers)) |
| **D10** | **Agent containers' internet** | one `egress` network with ICC off (needs `br_netfilter`, ASM-29) / one shared egress network with ICC kept apart by root's nftables `bridge` and inet `forward` tables (no `br_netfilter`; lab/029, stand-ins only) / one egress network per run (no `br_netfilter`, one more `/28` per run from the broker's range) | **Shared egress with ICC off** where `br_netfilter` is available; else root's bridge and forward tables, in the same root-owned file as D12's rule. Never `DOCKER_IGNORE_BR_NETFILTER_ERROR`: under it Docker records ICC off and leaves it on (lab/029) |
| **D11** | **ARCHITECTURE.md**: rules 7, 8, 9, 15, 17, 28, 33 and 35 reworded, diagrams redrawn | accept / amend | Accept the rewording in [affected-ids.md](affected-ids.md#layers-and-rules). It changes only on the user's explicit word (CLAUDE.md) |
| **D12** | **Other local users and the agent's and demo's ports** on the egress network (the host has an address there, so they reach a dev server on `0.0.0.0`, as they do today on the default `bridge`) | a root-owned nftables rule rejecting new connections from the host into the egress subnet (ASM-38) / accept today's exposure | **The rule**, where other users share the host, with a TCP reset **and** a catch-all line (a TCP-only rule left UDP open, lab/038), installed after any firewall manager that reloads the ruleset. Without it the user's condition is not met for agent and sibling containers |
| **D13** | **Keeping SVC-42 ("every process it started") without systemd scopes**: a double-forked escapee outlives a job's timeout in a job container (ASM-34 refuted, lab/034) | (b) the executor sweeps its container whenever no job runs / one job container per long job (run job, `Worker`) besides the sweep / a cgroup per job (exact, needs cgroup delegation; not tried) | **The sweep in both executors**, and a container of its own for a long-running job where escapees must not wait for it to end. The static `jobs` executor has no run end as a backstop, so it needs the sweep in any case |
| **D14** | **Old Docker engines** | refuse to install below Engine 28 / let the broker's `network.create` fail | **install-host.sh refuses below 28**, with a clear message. Engine 27 refuses the isolated mode outright (lab/030), so the broker fails closed anyway, but late |

**Contradictions found**: none between requirements. Two tensions between the user's design and
the current code are named as D8. One between the user's wording and the recommendation is D9:
"each run's processes get a container of their own" can mean one container each, and two
containers are recommended.
