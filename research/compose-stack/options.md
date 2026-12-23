**Feasibility:** no assumptions

# Recommendation, trade-offs, and the comparison with A′

Criteria from [plan.md](plan.md), in order: security, the user's condition, behaviour kept,
simplicity, blast radius and effort, operability. "Fact" marks what code, documentation, lab
verdicts or N1–N5 show. The rest is inference. Updated 2026-12-20 with the PoC engineer's verdicts
on ASM-25..38 ([results.md](results.md)); no new research.

## Access control: three variants of the user's design

| | **N: networks only** (the user's wish) | **T: networks + tokens** (the user's fallback) | S: sockets in mounted directories |
|---|---|---|---|
| How a service tells its caller | the ingress device the connection came in on, alone (C4; never the peer address, lab/028). The plugin or agent name is claimed | the token (HMAC) for the name and run. Networks only decide reachability | as today: the socket it came in on, plus tokens. Sockets bind-mounted only into the containers allowed |
| Other local users | kept out by isolated networks (ASM-25: shown in stand-ins, real host to run) | the same, and a token too | 0700 directories, as today |
| Agent container vs services | its run's box network only | the same | its run sockets only (ASM-05, lab/005: confirmed) |
| Run R vs run S | separate networks: a **boundary**, stronger than today's guardrail | the same, and the token | the token: a guardrail, as today |
| Plugin A vs B within a run | claimed: a guardrail (SVC-33 already says so) | the token: a guardrail | the token: a guardrail |
| Descriptor handoffs (`pass_socket`, `token_fd`) | redesigned as listeners on the box network | the same | kept (ASM-06, lab/006: confirmed) |
| New mechanisms | broker network ops, their matrix and read-back, per-interface listeners with strict `rp_filter`, an address range, Engine ≥ 28, `br_netfilter` (or root's bridge tables), root's egress table, the executors' sweep | N's, and the tokens on the TCP wire | none: same-path socket mounts per container |
| Removed mechanisms | the service key, tokens, run sockets, 0700 checks (all but the CLI's) | run sockets, most 0700 checks | none |
| Rests on | shown: ASM-26, -27, -30 (and ASM-28's refutation, absorbed by C4); **on a real host: ASM-25, -29, -37, -38** | shown: ASM-26, -30, -31; on a real host: ASM-25, -29, -37, -38 (identity no longer rests on networks, so a failure there leaves the tokens as the boundary) | lab/005, lab/006 (confirmed), ASM-35 (doable) |

**Inference**: S is the least work, because it is today's mechanism carried across containers.
But it does not do what the user asks (networks), and it leaves run R vs run S a guardrail. N and T
both close today's real gaps: agent containers reaching each other on the default bridge (N3),
plugin and agent code having driver access (once the code the drivers run today moves to the
`jobs` executor, C5), and, **with root's firewall rule on `egress`** (ASM-38), other local users
reaching demos and agent ports.

## Recommendation

**Adopt the user's compose design. Start with T (tokens kept). Switch to N, networks only, once
ASM-25, ASM-29, ASM-37 and ASM-38 are `doable` on a real host; if ASM-25 or ASM-37 is refuted there,
stay with T.** Confidence: medium-high that the condition holds between containers (shown on both
backends, Engines 28 and 29), medium for the host side (ASM-25, -37 and -38 shown in stand-ins only; ASM-29's hypothesis not run anywhere, only root's nftables alternative in stand-ins).

**What the PoC results changed** ([results.md](results.md)):

- **Shown**: cross-network isolation even with `NET_ADMIN` (ASM-26), the ingress device as the
  caller's network (ASM-27), the broker's API version with older engines failing closed (ASM-30),
  scale (ASM-31), and the run containers, liveness, root's unit and the web relay (ASM-32, -33, -35,
  -36). The design's process model and start-up are no longer open questions.
- **C4 is restated**: by the ingress device **alone**. A `NET_ADMIN` client completes a connection
  with a spoofed peer address in another network's subnet on isolated networks (ASM-28 refuted), but
  it arrives on its own network's listener, so no identity is lost. Every service runs with
  `rp_filter=1` (compose `sysctls:`) and refuses and logs a peer outside the listener's subnet.
- **The job executors sweep** their container whenever no job runs, or a long job gets a container
  of its own, to keep SVC-42 (ASM-34 refuted for today's `jobs.run` unchanged). The static `jobs`
  executor has no run end as a backstop.
- **The web server's listener is bound to `front`**, never `0.0.0.0` (ASM-36's condition).
- **Host checks**: `br_netfilter` loaded and `DOCKER_IGNORE_BR_NETFILTER_ERROR` never set (or root's
  nftables bridge and forward tables); root's egress table with a catch-all line for UDP; the broker's
  read-back of every network it makes (no IPv4 address on its bridge, `EnableIPv6: false`).
- **Still open**: the four real-host runs, which are the user's step ([results.md](results.md#the-real-host-runs-an-open-step-for-the-user)).
  Under T, building everything N needs (listeners by ingress device, networks, sweep) loses nothing if
  a real host disappoints.

- **The user's condition holds at the granularity of containers** under C1–C6
  ([findings/03](findings/03-identity.md#can-the-users-condition-be-met)). The distinctions
  networks cannot express (plugin names within one run job or among polling jobs) are a guardrail
  today (SVC-33) and stay one as claimed names. **No boundary is lost, and three are gained**:
  run vs run, plugin code vs driver ops (the code the drivers run today moves to the `jobs`
  executor), and agent vs agent. A fourth, other local users vs agent and demo ports, needs a
  root-owned firewall rule besides the networks (C6, ASM-38).
- **Run containers, plus a job executor per principal** (J3), keep SVC-38 by construction and keep
  plugin code off networks it does not belong on (C5).
- **Root's unit runs compose** from root-owned files (R1). The broker adds `network.*`,
  `stack.run`, `stack.restart` and `stack.status`, typed and with a label matrix (L1 extended, not
  loosened, never a docker argv).
- **The host CLI keeps one unix socket.** An isolated network has no host address, so a host client
  cannot join one.

### Trade-offs

- **Cost**: roughly 2.2× A′'s effort, 48–71 days ([migration.md](migration.md)), about 3 more than
  before the lab results. The broker gains its first
  ops that change Docker's networking, and that code is root's.
- **Host prerequisites**: Docker Engine ≥ 28.0 (the isolated mode; Engine 28 release notes; Engine 27
  refuses it, so an old host fails closed, lab/030), `br_netfilter` (ICC off on the egress network, N4,
  lab/029; or root's own bridge tables), an address range that clashes with no LAN
  or VPN, and a root-owned nftables rule for the egress network (ASM-38). Today's design needs
  none of them.
- **Latency**: about 1–1.5 s more per run start (3 creates and 6–8 connects at 0.06 and 0.14–0.16 s
  median, lab/031, plus two container starts at ≈0.5 s). Jobs pay about 1 ms under J3 (lab/034). A
  service's re-creation leaves its runs unreachable for about 3.5 s until it reconnects (lab/032).
- **Fewer mechanisms in the services** (no tokens, no service key, no run-socket directories, no
  SCM_RIGHTS on the wire). **More in the broker and the networks.** Whether that is "simpler"
  depends on where the user counts. The services' code gets simpler and the host's set-up gets
  more complex.
- **Unchanged gap**: the web UI's published port has no login on loopback, so every local user can
  start sandboxes as the user (`drivers/web/main.py:18,87`). The networks neither open nor close
  it (decision D6).
- **Gains**: an image update ends no session (run containers keep their image), unlike A′. Each
  service sees only its own state, not all of `$HOME`. Demos and agent ports are no longer
  published, and with root's firewall rule on `egress` (ASM-38) no longer open to every local
  user.

## Comparison with A′

| | A′ (one host-side container, [docker-stack](../docker-stack/options.md)) | **This design (compose, N)** |
|---|---|---|
| Containers | 1 static + agent containers | 11–12 static + 3–6 per run |
| Network | host networking | no host networking; isolated networks per principal |
| Process model | unchanged (`Popen`, `/proc`, SCM_RIGHTS, pids) | run containers, container ids for pids, a job executor, listeners for `pass_socket` |
| SVC-38 | a supervisor's process groups (lab/013: confirmed) | by construction (ASM-32, lab/032: confirmed) |
| Image update | **ends every session** | ends none (run containers keep their image) |
| Isolation | none beyond today: all of `$HOME`, host network (A′'s D1: "operational only") | **real**: per service, per run, per principal |
| Access control | today's sockets and tokens | networks (or tokens, T) |
| L1 change | none (S1) | new ops: networks, `stack.*` |
| Layer change | none | rule 7's exception gone, client half to L4 |
| Host prerequisites | Docker, `--userns host` where remapped | + Engine ≥ 28, `br_netfilter` (or root's bridge tables), root's egress table, an address range |
| Effort | 22–33 days ([migration](../docker-stack/migration.md); +3–5 for S2) | **48–71 days** |
| IDs changed | ~55 substance + ~95 wording | ~70 substance + ~95 wording |

**When A′ is the better choice**: if the goal is operational (no user systemd, no lingering, no
host tools) and not isolation. It is less than half the work. **When this design is the better
choice**: if the goal includes isolation between services, runs and plugin code, or sessions that
survive image updates. That is decision D1 in [decisions.md](decisions.md), the same question
A′'s research asked.
