**Feasibility:** open

# 3. Callers, tokens, and what networks can express

Code and spec at commit e6cb91fc. Network facts from [02-networks](02-networks.md) and
[N1–N2](../experiments/n1-networks.md).

## How a service tells its callers apart today

| Caller | How it is established | Source |
|---|---|---|
| the driver | **no token, on the daemon's own socket, from a process of the daemon's own uid** (SO_PEERCRED) | SVC-24; `src/services/interface/server/__init__.py:550-554` |
| `plugin:<name>@<run>`, `agent:<name>@<run>` | a token: the identity and its HMAC-SHA256 under the user's service key (`service.key`, 0600) | SVC-25, SVC-29 |
| `plugin:<name>` (a polling job) | a token, as above | SVC-25 |
| `container@<run>` | **the socket the request arrives on**: a run socket, whatever token it carries | SVC-26, SVC-39 |
| each op | declares the caller kinds it takes. A refusal names caller and op | SVC-27; rule 9 |
| a run's caller about another run | refused | SVC-31 |

**Fact**, SVC-33 (SECURITY.md): "The sandbox shall treat callers' identities among the user's own
plugins and agents (which run as the same user and can read each other's tokens) as a guardrail
…, not as a boundary; **the boundaries are the user's own sockets (SVC-12) and the run sockets**,
which give a container's request the identity `container@<run>` alone."

**Inference** (high): today the token is a guardrail on top of two real boundaries, "a process of
my uid" and "which socket". All plugin code of a run runs in **one process**, the run job (rule 35),
so the plugins there share every token anyway. Any plugin code can also read `service.key`, which
is a file of the user's, and mint any identity, the driver's too. The **boundaries** are what
networks would have to replace. The tokens only need replacing as a guardrail.

## Each distinction, and whether network membership can express it

| Distinction an op depends on | Today | By network membership alone? |
|---|---|---|
| **the driver alone** may call `open_run`, `close_run`, `forget_run`, start, stop, attach, views | any process of the user's uid on `daemon.sock`, **plugin code included** | **Yes, and stronger than today**, if only driver containers (web, delegation, the run's own container) are on the services' driver networks, and **no plugin or agent code runs in those containers**. Today the drivers run some themselves: status commands, an agent's sign-in, `models`, `suggest`, `after_sign_in` and `forget_run` hooks ([01](01-inventory.md#plugin-and-agent-code-the-drivers-run-today)). They move to the `jobs` executor (C5) |
| **one run's plugin must not reach another run's** (SVC-31) | the token's `@<run>` (a guardrail: SVC-33) | **Yes, and stronger than today**: one hooks network per run, holding only that run's job container(s) and the services |
| the run's **agent container** vs the run's hooks | run socket vs token | **Yes**: a box network per run, apart from its hooks network |
| a **sibling** container (demo, VS Code) vs the agent container, for credproxy routes (`containers`: sandbox, siblings, SEC-15) | two socket directories (`sandbox/`, `siblings/`) | **Yes**: a sibling network per run |
| the gcp-vm broker acting as `plugin:gcp-vm@<run>` | the plugin's token on an inherited descriptor (`token_fd()`, SVC-32) | **Yes for the run**: its container is on the run's hooks network. The plugin name is claimed |
| **plugin A vs plugin B within one run job**, plugin vs agent there | the token's name | **No**: one process, one container. A guardrail today (SVC-33), and it stays one as a *claimed* name |
| **`plugin:A` vs `plugin:B` among polling jobs** | the token's name; each worker is a process apart (POLL-10, SEC-30) | **No**, unless each plugin's jobs get a container and a network of their own. A guardrail today: any job can read `service.key` |
| **other local users** | the 0700 directories (SVC-12, POLL-23) | **Only on isolated internal networks** (ASM-25). A plain or `internal` network is open to every local user (N1) |
| the **host CLI** (`run.sh`) as the driver | SO_PEERCRED on `daemon.sock` | **No**: an isolated network has no address on the host, so the host cannot join. **A unix socket stays for host clients** |
| remote hosts | not reachable (unix sockets) | Yes, if no service port is published (Engine ≥ 28 blocks direct routing, [02](02-networks.md)) |

## What would be lost without tokens

- **Identity in logs and refusals**: kept at the granularity networks give (`run R's hooks`,
  `run R's container`, `driver`, `polling jobs`). The plugin or agent name becomes a **claimed**
  field of the request, logged and named in refusals as claimed. It is no weaker than today's
  guardrail, since the plugins of a run share one process.
- **Per-plugin separation of polling jobs** (SEC-30's "nor read another plugin's … tokens from its
  memory" stays true: workers are still processes apart). The per-plugin *authorisation* at the
  plugin data service (each plugin its own private state, DATA-02..04) becomes guardrail-only for
  polling jobs, as it already is for run jobs.
- **The gcp-vm broker's token on an inherited descriptor**: no longer needed. Its container's
  network says "run R's hooks", and it names itself `gcp-vm`.
- **`service.key`, SVC-29/30, SVC-32, SVC-45**: deleted.
- **Unix-socket semantics** the code relies on: SO_PEERCRED (the driver), SCM_RIGHTS
  (`pass_socket`, open_run's stdout and stderr, `wire.py:12-14,114-144`). TCP carries neither.
  Each one needs a new form ([04-processes](04-processes.md)).

## Can the user's condition be met?

The condition: **no container that is not authorized may reach a service or another container.**

**Verdict: yes, at the granularity of containers, if all six of these hold.** Each rests on
[NET] assumptions that are still `untested`. C6 needs a root-owned firewall rule beyond Docker's
own networks:

| # | Condition | Why | Rests on |
|---|---|---|---|
| C1 | Every network a service, a driver or a plugin process **listens on** is `internal` with the **isolated** gateway mode, **for IPv4 and IPv6 alike**: IPv6 off on the network (or `gateway_mode_ipv6=isolated` too). The port-publishing page sets the mode per address family (`gateway_mode_ipv4`, `gateway_mode_ipv6`), and a daemon's `default-network-opts` may turn IPv6 on | otherwise every local user reaches it (N1), over IPv4 or over an IPv6 gateway address | ASM-25, ASM-30, ASM-37 |
| C2 | **No container of the stack on host networking**, and no service port published. The web UI's own port is the one published port, as today | host mode bypasses every network (02) | — (Docker docs) |
| C3 | **One network per client principal**: per caller kind and run. Its clients are that principal's containers alone, and every other member is a **server of core code** (a service). Each service has a driver network of its own, so no service is a client on another's | members of one network cannot be told apart (ARP, N2). Servers sharing a network can call each other as its client principal, so they must be trusted code (C5), and none may reach another's driver ops | ASM-26 |
| C4 | Every listener tells its caller by the **network the connection came in on** (one `SO_BINDTODEVICE` listener per interface, or the peer address's subnet), **never by the local address**, and serves there only that network's principal's ops | a caller with `NET_ADMIN` reaches a multi-homed service at its address on another network (N2) | ASM-27, ASM-28 |
| C5 | **Plugin and agent code never runs in a container that is on a network of a principal it is not**: no jobs in the service containers, no hooks in the run's own (driver) container, and none of the code the drivers run today in the `web` or `delegation` containers | a job inside the credentials container would be on every run's hooks network; a status command in `web` would be on every driver network | ASM-34 |
| C6 | Agent and sibling containers' internet access lets them reach **neither each other nor be reached from the host**: one egress network with inter-container communication off, and a root-owned firewall rule that rejects new connections from the host's own processes into its subnet. Their listeners are the agent's code, so C4 cannot bind them | today's default `bridge` lets them reach each other (N3). An egress network cannot be internal, so the host keeps an address on it and every local user reaches their ports (N1: `H -> xa` connected; "all ports of containers on bridge networks are accessible from the Docker host", port-publishing page) | ASM-29, ASM-38 |

**Where it falls short of "networks only":**

1. **Host clients**: the CLI on the host cannot join an isolated network. It keeps a unix socket
   in a 0700 directory (today's SVC-12 for the sandbox service alone), bind-mounted into the
   sandbox container. This is no token, so it does not contradict the user's goal, but it is not
   a network.
2. **Identities finer than a container** (plugin names within a run job or among polling jobs)
   cannot be expressed. They become claimed names. **SVC-33 already counts them as a guardrail
   only, so no boundary is lost.**
3. **Agent and sibling containers need internet access**, so they sit on a network that cannot
   be isolated. Keeping the host's other users off their ports takes a firewall rule of root's
   (C6, ASM-38), not a network option. Today that exposure exists too (the default `bridge`), so
   without the rule nothing is worse than today, but the condition is not met for them.
4. The web UI's published port remains reachable by every local user, as it is today with no
   login on loopback (`drivers/web/main.py:18,87`, WEB-144). That is a pre-existing gap, not one
   the networks open.

**So, by the user's own rule**: once ASM-25..30, ASM-37 and ASM-38 are `doable`, the **HMAC tokens can go**, and
networks decide both reachability and the caller's run and role. The plugin or agent name is a
claimed field, a guardrail as SVC-33 says. If any of ASM-25..28 or ASM-37 is refuted, **the tokens stay**
(carried over TCP as today's wire carries them) and networks decide reachability only.

Confidence: **medium-high**. The Docker documentation and N1/N2 agree. The rest is testing on a real
host, the nftables backend, and the broker's API version.

## Assumptions to prove

Rows of [../../assumptions.md](../../assumptions.md). **[NET]** marks those network-only access
control rests on. The other [NET] rows the conditions cite (ASM-25, -26, -29, -30, -37, -38) are
on [02-networks](02-networks.md#assumptions-to-prove).

- **ASM-27 [NET]**: a service tells a caller's network correctly by the ingress device (unprivileged `SO_BINDTODEVICE`) or the peer's subnet, and wrongly by the local address. [N2](../experiments/n1-networks.md#n2-a-caller-with-net_admin-against-a-multi-homed-service) already settles it in the sandbox.
- **ASM-28 [NET]**: a caller that gives itself an address in another network's subnet cannot complete a connection there. N2 already settles it in the sandbox.
