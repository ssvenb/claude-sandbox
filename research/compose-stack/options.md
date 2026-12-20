**Feasibility:** no assumptions

# Recommendation, trade-offs, and the comparison with A′

Criteria from [plan.md](plan.md), in order: security, the user's condition, behaviour kept,
simplicity, blast radius and effort, operability. "Fact" marks what code, documentation, lab
verdicts or N1–N5 show. The rest is inference.

## Access control: three variants of the user's design

| | **N: networks only** (the user's wish) | **T: networks + tokens** (the user's fallback) | S: sockets in mounted directories |
|---|---|---|---|
| How a service tells its caller | the network the connection came in on (C4). The plugin or agent name is claimed | the token (HMAC) for the name and run. Networks only decide reachability | as today: the socket it came in on, plus tokens. Sockets bind-mounted only into the containers allowed |
| Other local users | kept out by isolated networks (ASM-25) | the same, and a token too | 0700 directories, as today |
| Agent container vs services | its run's box network only | the same | its run sockets only (ASM-05, lab/005: confirmed) |
| Run R vs run S | separate networks: a **boundary**, stronger than today's guardrail | the same, and the token | the token: a guardrail, as today |
| Plugin A vs B within a run | claimed: a guardrail (SVC-33 already says so) | the token: a guardrail | the token: a guardrail |
| Descriptor handoffs (`pass_socket`, `token_fd`) | redesigned as listeners on the box network | the same | kept (ASM-06, lab/006: confirmed) |
| New mechanisms | broker network ops and their matrix, per-interface listeners, an address range, Engine ≥ 28, `br_netfilter` | N's, and the tokens on the TCP wire | none: same-path socket mounts per container |
| Removed mechanisms | the service key, tokens, run sockets, 0700 checks (all but the CLI's) | run sockets, most 0700 checks | none |
| Rests on | ASM-25..30, ASM-37, ASM-38 **[NET]** | ASM-25, -26, -29..31, -37, -38 (identity no longer rests on networks) | lab/005, lab/006 (confirmed), ASM-35 |

**Inference**: S is the least work, because it is today's mechanism carried across containers.
But it does not do what the user asks (networks), and it leaves run R vs run S a guardrail. N and T
both close today's real gaps: agent containers reaching each other on the default bridge (N3),
plugin and agent code having driver access (once the code the drivers run today moves to the
`jobs` executor, C5), and, **with root's firewall rule on `egress`** (ASM-38), other local users
reaching demos and agent ports.

## Recommendation

**Adopt the user's compose design with N, networks only, once ASM-25..ASM-30, ASM-37 and ASM-38
are confirmed. Until then, and if any of ASM-25..28 or ASM-37 is refuted, use T.** Confidence: medium. Docker's documentation
and this sandbox's N1/N2 agree, and a real host is still to be shown.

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

- **Cost**: roughly 2–2.5× A′'s effort ([migration.md](migration.md)). The broker gains its first
  ops that change Docker's networking, and that code is root's.
- **Host prerequisites**: Docker Engine ≥ 28.0 (the isolated mode; Engine 28 release notes),
  `br_netfilter` (ICC off on the egress network, N4), an address range that clashes with no LAN
  or VPN, and a root-owned nftables rule for the egress network (ASM-38). Today's design needs
  none of them.
- **Latency**: about 1–1.5 s more per run start (≈12 network connects at ≈0.1 s each, N5, plus two
  container starts at ≈0.5 s). Jobs pay no container start under J3.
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
| SVC-38 | a supervisor's process groups (lab/013: confirmed) | by construction (ASM-32) |
| Image update | **ends every session** | ends none (run containers keep their image) |
| Isolation | none beyond today: all of `$HOME`, host network (A′'s D1: "operational only") | **real**: per service, per run, per principal |
| Access control | today's sockets and tokens | networks (or tokens, T) |
| L1 change | none (S1) | new ops: networks, `stack.*` |
| Layer change | none | rule 7's exception gone, client half to L4 |
| Host prerequisites | Docker, `--userns host` where remapped | + Engine ≥ 28, `br_netfilter`, an address range |
| Effort | 20–31 days (+3–5 for S2) | **45–68 days** |
| IDs changed | ~55 substance + ~95 wording | ~70 substance + ~95 wording |

**When A′ is the better choice**: if the goal is operational (no user systemd, no lingering, no
host tools) and not isolation. It is less than half the work. **When this design is the better
choice**: if the goal includes isolation between services, runs and plugin code, or sessions that
survive image updates. That is decision D1 in [decisions.md](decisions.md), the same question
A′'s research asked.
