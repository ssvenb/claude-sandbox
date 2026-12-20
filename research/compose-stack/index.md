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

**Verdict on "networks only"**: the user's condition, that no container that is not authorized may
reach a service or another container, **can be met at the granularity of containers**, if six
conditions hold ([findings/03](findings/03-identity.md#can-the-users-condition-be-met)). The ones
that matter most:

- every network anything listens on is `internal` **with the isolated gateway mode** (Engine ≥ 28),
  **with IPv6 off** (the mode is set per address family). A plain or merely `internal` network is
  open to **every local user** on the host, which this research's
  [N1](experiments/n1-networks.md) shows;
- services tell a caller by the **network it came in on**, never by their own address. A caller
  with `NET_ADMIN` reaches a multi-homed service at its address on another network
  ([N2](experiments/n1-networks.md));
- **no plugin or agent code runs in a container on a principal's network it is not**. That
  includes the code the web server and the driver interface run today (status commands, an
  agent's sign-in, `models`, `forget_run` hooks), which moves to the `jobs` executor. Each
  service gets a driver network of its own, so no service can act as another's driver;
- agent and demo containers need an egress network, which **cannot be isolated**. Keeping other
  local users off their ports needs a **root-owned firewall rule** on top of the networks
  (ASM-38). Without it the condition is not met for them, which is no worse than today.

Networks then replace the HMAC tokens as the *boundary*. They cannot tell plugins apart within one
run job, or among polling jobs. **SVC-33 already counts those as a guardrail only**, so they become
claimed names and no boundary is lost. The **host CLI keeps one unix socket**, because a host
process cannot join an isolated network. All of this rests on **ASM-25..ASM-30, ASM-37 and ASM-38
[NET]**, still `untested`. Until they pass, keep the tokens (variant T).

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
only) once ASM-25..30, ASM-37 and ASM-38 are `doable`. Confidence: medium.

**Trade-offs**: about **45–68 working days**, against A′'s 20–31. The broker gains network ops (root
code). The host needs Engine ≥ 28, `br_netfilter` and an address range. Run starts take about
1–1.5 s longer. **Gains over A′ and today**: real isolation per service, run and principal; an
image update ends no session; plugin and agent code loses the driver's reach; agent containers no
longer reach each other on the default bridge (N3); and, with a root-owned firewall rule on the
egress network (ASM-38), demos and agent ports are no longer open to every local user.

**Open decisions** D1–D12: [decisions.md](decisions.md). **Rules and IDs**: rules 7, 8, 9, 15, 17,
28, 33 and 35, and about 70 requirement IDs in substance: [affected-ids.md](affected-ids.md).
**Migration**: [migration.md](migration.md). **The stack itself** (compose, broker ops, networks,
spawner): [design.md](design.md).

## Assumptions

ASM-25..ASM-38, all `untested`, in [../assumptions.md](../assumptions.md). **[NET]** marks
ASM-25..30, ASM-37 and ASM-38, which network-only access control rests on.

| ID | On | Short |
|---|---|---|
| ASM-25 [NET] | [02](findings/02-networks.md) | an isolated internal network keeps every host process out |
| ASM-26 [NET] | [02](findings/02-networks.md) | no container reaches another network's container, even with `NET_ADMIN`, on either backend |
| ASM-27 [NET] | [03](findings/03-identity.md) | the ingress device or peer subnet names the caller's network; the local address does not |
| ASM-28 [NET] | [03](findings/03-identity.md) | a spoofed source address in another network's subnet completes no connection |
| ASM-29 [NET] | [02](findings/02-networks.md) | ICC off keeps an egress network's members apart, with internet access |
| ASM-30 [NET] | [02](findings/02-networks.md) | the broker's Engine API version can create isolated networks |
| ASM-31 | [02](findings/02-networks.md) | 300 run networks, 150 on one container, under 0.5 s an operation |
| ASM-32 | [04](findings/04-processes.md) | run containers outlive a service's re-creation, which re-attaches to their networks |
| ASM-33 | [04](findings/04-processes.md) | liveness by container id within 10 s, no pid |
| ASM-34 | [04](findings/04-processes.md) | the per-run job executor keeps timeouts, limits and the process-group kill |
| ASM-35 | [05](findings/05-who-runs-compose.md) | root's unit runs compose at boot; re-creating a service leaves run containers alone |
| ASM-36 | [06](findings/06-web.md) | the web server relays HTTP and WebSocket over a run network, unreachable from the agent |
| ASM-37 [NET] | [02](findings/02-networks.md) | with IPv6 on by the daemon's defaults, `EnableIPv6: false` leaves host processes no IPv6 way in |
| ASM-38 [NET] | [02](findings/02-networks.md) | root's nftables rule keeps host processes off the egress network's containers, which keep their internet |

## Pages

- [plan.md](plan.md): question, decision, constraints, criteria, method
- [design.md](design.md): compose layout, networks, broker ops, per-run containers and spawner
- [options.md](options.md): recommendation, trade-offs, N vs T vs S, comparison with A′
- [affected-ids.md](affected-ids.md): rules and requirement IDs
- [migration.md](migration.md): phases and effort
- [decisions.md](decisions.md): D1–D12
- [sources.md](sources.md): documentation, code, prior work
- findings/ [1 inventory](findings/01-inventory.md) · [2 networks](findings/02-networks.md) · [3 identity](findings/03-identity.md) · [4 processes](findings/04-processes.md) · [5 who runs compose](findings/05-who-runs-compose.md) · [6 web](findings/06-web.md) · [7 paths](findings/07-paths.md)
- experiments/ [N1–N5 networks](experiments/n1-networks.md)
