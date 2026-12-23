**Feasibility:** no assumptions

# Compose stack: the user's design, one container per service, networks for access

Research of 2026-12-20, against commit e6cb91fc. Question, constraints and criteria:
[plan.md](plan.md). How this wiki is kept: [../SCHEMA.md](../SCHEMA.md). Prior work it builds on:
[../docker-stack/](../docker-stack/index.md) (A′) and lab/001..024.

## Answer in brief

**The design holds, with changes.** Every service, the web server, the orchestrator driver (the
delegation service) and the plugins' separate processes (vs-code's server, gcp-vm's broker,
git-workspace's commands; dev-server's demo is already a container) each run in a container of one
compose project. Root's system unit starts it from root-owned files. Each run gets **two**
containers on demand: `run-<R>` (holder and the run's own process, core code) and `job-<R>` (the
run job and an executor for the run's mints and providers). Jobs without a run go to one static
`jobs` executor. The broker gains typed `network.*` and `stack.*` ops with a label matrix (L1
extended, not loosened, never a docker argv).

**Verdict on "networks only"** (restated 2026-12-20 with the PoC engineer's lab/025..038,
[results.md](results.md)): the user's condition, that no container that is not authorized may
reach a service or another container, **can be met at the granularity of containers**, if six
conditions hold ([findings/03](findings/03-identity.md#can-the-users-condition-be-met)).

- **Now shown** (stand-in hosts, Engines 28.0.4 and 29.10.2, both firewall backends): no container
  reaches another network's container, even with `NET_ADMIN` (ASM-26); a multi-homed service tells
  the caller's network by the **ingress device** (ASM-27); the broker's `/v1.41` makes isolated
  networks and Engine 27 refuses them, so old engines fail closed (ASM-30); 300 networks and 150 on
  one container, every op under 0.35 s (ASM-31); run containers, liveness, root's unit and the web
  relay (ASM-32, -33, -35, -36).
- **Refuted, and folded in**: a `NET_ADMIN` client with a spoofed source in another network's subnet
  **does** complete a connection on isolated networks (ASM-28), though on its own network's listener.
  So services decide by the ingress device **alone**, never by the peer address or its subnet, with
  `rp_filter=1` and a peer-subnet check as defence in depth. That costs no identity. And today's
  `jobs.run` in a job container lets a double-forked escapee outlive a timeout (ASM-34), so the job
  executors **sweep** their container whenever no job runs.
- **Still resting on a real host** (`inconclusive`; ASM-25, -37 and -38 matched in the stand-ins,
  while **ASM-29's hypothesis has not run anywhere**, as the sandbox has no `br_netfilter`, and only
  root's nftables alternative ran, in stand-ins): ASM-25
  (other local users kept off isolated networks), ASM-29 (egress members kept apart, `br_netfilter`),
  ASM-37 (no IPv6 way in) and ASM-38 (root's egress rule, also across `systemctl restart docker`).
  **Until all four are `doable`, variant T (tokens kept) is the safe start.** The four real-host runs
  are **an open step for the user**: commands in [results.md](results.md#the-real-host-runs-an-open-step-for-the-user).

The conditions that matter most:

- every network anything listens on is `internal` **with the isolated gateway mode** (Engine ≥ 28),
  **with IPv6 off** (the mode is set per address family). A plain or merely `internal` network is
  open to **every local user** on the host, which this research's
  [N1](experiments/n1-networks.md) shows;
- services tell a caller by the **ingress device alone** (one `SO_BINDTODEVICE` listener per
  interface), never by their own address nor by the caller's. A caller with `NET_ADMIN` reaches a
  multi-homed service at its address on another network ([N2](experiments/n1-networks.md), lab/027),
  and can claim another network's address as its source (lab/028);
- **no plugin or agent code runs in a container on a principal's network it is not**. That
  includes the code the web server and the driver interface run today (status commands, an
  agent's sign-in, `models`, `forget_run` hooks), which moves to the `jobs` executor. Each
  service gets a driver network of its own, so no service can act as another's driver;
- agent and demo containers need an egress network, which **cannot be isolated**. Keeping other
  local users off their ports needs a **root-owned firewall rule** on top of the networks
  (ASM-38, with a catch-all line for UDP). Without it the condition is not met for them, which is no
  worse than today. Their ICC-off needs `br_netfilter`, which install-host.sh checks; nothing may set
  `DOCKER_IGNORE_BR_NETFILTER_ERROR` (lab/029).

Networks then replace the HMAC tokens as the *boundary*. They cannot tell plugins apart within one
run job, or among polling jobs. **SVC-33 already counts those as a guardrail only**, so they become
claimed names and no boundary is lost. The **host CLI keeps one unix socket**, because a host
process cannot join an isolated network. Of the [NET] assumptions, ASM-26, -27 and -30 are
`doable`, ASM-28 is `not doable` (which C4's restatement absorbs), and **ASM-25, -29, -37 and -38 are
`inconclusive` until run on a real host**. Until then, keep the tokens (variant T).

```mermaid
flowchart LR
  subgraph host["host"]
    broker["Docker broker (L1, root)"]
    unit["root's unit: docker compose"]
    cli["claude-sandbox CLI"]
  end
  subgraph proj["compose project (user's uid, no host network)"]
    svcs["7 services"]
    web["web (+ oauth2-proxy)"]
    jobs["jobs executor"]
    wp["vs-code server, web commands"]
  end
  subgraph perrun["per run R (broker-made)"]
    runc["run-R"]
    jobc["job-R"]
    agent["agent + siblings"]
  end
  unit --> proj
  cli -->|"sessions/daemon.sock"| svcs
  svcs -->|"broker.sock"| broker
  runc -->|"broker.sock"| broker
  broker --> perrun
  web -- "drv-* nets" --> svcs
  runc -- "drv-* nets" --> svcs
  jobc -- "hooks-R" --> svcs
  agent -- "box-R / sib-R" --> svcs
  web -- "box-R / sib-R (client)" --> agent
```

**Recommendation** ([options.md](options.md)): adopt the design if isolation is the goal (D1).
Start with **T** (networks for reachability, tokens for identity), and switch to **N** (networks
only) once **ASM-25, ASM-29, ASM-37 and ASM-38** are `doable` on a real host (the user's open step).
Build C4 by ingress device alone and the executors' sweep from the start: T needs them too.
Confidence: medium-high for the container-to-container part (shown), medium for the host side.

**Trade-offs**: about **48–71 working days**, against A′'s 22–33 (the executors' sweep, the broker's read-back
and the host checks and egress tables the lab results call for add about 3; [migration.md](migration.md)). The broker gains
network ops (root code). The host needs Engine ≥ 28 (older ones fail closed), `br_netfilter` (or
root's bridge tables) and an address range. Run starts take about 1–1.5 s longer (lab/031), and a
service's re-creation leaves its runs unreachable for about 3.5 s (lab/032). **Gains over A′ and today**: real isolation per service, run and principal; an
image update ends no session; plugin and agent code loses the driver's reach; agent containers no
longer reach each other on the default bridge (N3); and, with a root-owned firewall rule on the
egress network (ASM-38), demos and agent ports are no longer open to every local user.

**Open decisions** D1–D12: [decisions.md](decisions.md). **Rules and IDs**: rules 7, 8, 9, 15, 17,
28, 33 and 35, and about 70 requirement IDs in substance: [affected-ids.md](affected-ids.md).
**Migration**: [migration.md](migration.md). **The stack itself** (compose, broker ops, networks,
spawner): [design.md](design.md).

## Assumptions

ASM-25..ASM-38 in [../assumptions.md](../assumptions.md), decided by the PoC engineer's lab/025..038
on 2026-12-20 ([results.md](results.md)). **[NET]** marks ASM-25..30, ASM-37 and ASM-38, which
network-only access control rests on.

| ID | On | Short | Status |
|---|---|---|---|
| ASM-25 [NET] | [02](findings/02-networks.md) | an isolated internal network keeps every host process out | inconclusive |
| ASM-26 [NET] | [02](findings/02-networks.md) | no container reaches another network's container, even with `NET_ADMIN`, on either backend | doable |
| ASM-27 [NET] | [03](findings/03-identity.md) | the ingress device names the caller's network; the local address does not | doable |
| ASM-28 [NET] | [03](findings/03-identity.md) | a spoofed source address in another network's subnet completes no connection | **not doable** |
| ASM-29 [NET] | [02](findings/02-networks.md) | ICC off keeps an egress network's members apart, with internet access | inconclusive |
| ASM-30 [NET] | [02](findings/02-networks.md) | the broker's Engine API version can create isolated networks | doable |
| ASM-31 | [02](findings/02-networks.md) | 300 run networks, 150 on one container, under 0.5 s an operation | doable |
| ASM-32 | [04](findings/04-processes.md) | run containers outlive a service's re-creation, which re-attaches to their networks | doable |
| ASM-33 | [04](findings/04-processes.md) | liveness by container id within 10 s, no pid | doable |
| ASM-34 | [04](findings/04-processes.md) | the per-run job executor keeps timeouts, limits and the process-group kill | **not doable** |
| ASM-35 | [05](findings/05-who-runs-compose.md) | root's unit runs compose at boot; re-creating a service leaves run containers alone | doable |
| ASM-36 | [06](findings/06-web.md) | the web server relays HTTP and WebSocket over a run network, unreachable from the agent | doable |
| ASM-37 [NET] | [02](findings/02-networks.md) | with IPv6 on by the daemon's defaults, `EnableIPv6: false` leaves host processes no IPv6 way in | inconclusive |
| ASM-38 [NET] | [02](findings/02-networks.md) | root's nftables rule keeps host processes off the egress network's containers, which keep their internet | inconclusive |

## Pages

- [plan.md](plan.md): question, decision, constraints, criteria, method
- [design.md](design.md): compose layout, networks, broker ops, per-run containers and spawner
- [results.md](results.md): the PoC engineer's verdicts on ASM-25..38, what they change, and the real-host runs
- [options.md](options.md): recommendation, trade-offs, N vs T vs S, comparison with A′
- [affected-ids.md](affected-ids.md): rules and requirement IDs
- [migration.md](migration.md): phases and effort
- [decisions.md](decisions.md): D1–D12
- [sources.md](sources.md): documentation, code, prior work
- findings/ [1 inventory](findings/01-inventory.md) · [2 networks](findings/02-networks.md) · [3 identity](findings/03-identity.md) · [4 processes](findings/04-processes.md) · [5 who runs compose](findings/05-who-runs-compose.md) · [6 web](findings/06-web.md) · [7 paths](findings/07-paths.md)
- experiments/ [N1–N5 networks](experiments/n1-networks.md)
