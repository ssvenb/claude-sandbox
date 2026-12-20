**Feasibility:** no assumptions

# Research plan: the user's compose stack, one container per service, networks for access

Written 2026-12-20, before the pages it plans, so that it survives a loss of context. Code and spec
at commit e6cb91fc.

## Question

How can claude-sandbox's host side run as a Docker Compose stack with one container per service,
following the user's design, and does that design hold? In particular: can Docker networks replace
the service sockets' 0700 directories and the HMAC caller tokens ("networks only") on the
condition that **no container that is not authorized may reach a service or another container**?

The user's design, as the task gives it:

- L1, the broker, stays the root host process. It may gain typed ops (networks, more images and
  container kinds), its checks are extended and not loosened, and it never takes a docker argv.
- L2 is used by the services (L3). The service interface's client side moves to L4, beside the
  plugin and agent interfaces. L5 uses L4 only (rule 7 loses its exception). Drivers use L5 only.
- One container per service daemon (sandbox, agent, credentials, plugin data, credproxy, poll,
  delegation), for the web UI server, for the orchestrator driver, and for each plugin that already
  runs as a separate process or container.
- Each run's processes (holder, the run's own process, the run job) get containers of their own,
  started on demand. A service restart ends no session (SVC-38).
- One compose file starts everything. Who runs `docker compose` is open: the user is not in the
  docker group (SEC-17).

## Decision it serves

Whether the user adopts their compose design (and with which access control: networks only, or
networks plus tokens), instead of the earlier recommendation A′
([../docker-stack/options.md](../docker-stack/options.md)). The user decides, and `spec/` changes
only on their word.

## Constraints

- L1 changes only by adding typed ops with checks at least as strict as today's
  (`src/broker/sandbox_api.py`, rule 28). No docker argv, no docker group (SEC-17).
- Long-lived secrets stay out of agent containers (SEC-09). The boundaries today are the user's
  own sockets and the run sockets (SVC-33), and other local users are kept out by 0700
  directories (SVC-12, POLL-23).
- Sessions survive a service restart (SVC-38) and are taken back (SVC-37).
- This research changes nothing outside `research/`.

## Criteria (in order)

1. Security: no boundary weaker than today's (agent containers, other runs, other local users,
   remote hosts), and no docker-group equivalent for the user or a container.
2. The user's condition for "networks only", checked as stated.
3. Behaviour kept: SVC-38, job limits and timeouts, the web UI's relays, the CLI, the orchestrator.
4. Simplicity, the user's stated goal: fewer mechanisms, not just different ones.
5. Blast radius (rules, requirements) and effort.
6. Operability: install, update, logs, restart.

## Method

1. Build on [../docker-stack/](../docker-stack/index.md) and the lab verdicts (lab/001..024)
   instead of repeating them: ASM-05, -06 and -07 (sockets, SCM_RIGHTS, pids across containers),
   ASM-01/-02 (broker by uid), ASM-14..17 (root's unit), ASM-12/-13 (jobs and holders).
2. Read the code for every caller kind, every process a service or plugin starts, and every socket
   or descriptor that crosses a process (src/services/interface, src/broker, plugins/*,
   drivers/web).
3. Docker networking from primary sources: the bridge driver and port-publishing pages, the
   Engine 28 release notes, the dockerd reference, the Compose networks reference, moby's source
   (default address pools).
4. Run cheap network experiments in this sandbox (Docker 29.10.2): host reach to internal and
   isolated networks, cross-network isolation, a NET_ADMIN caller against a multi-homed service,
   network counts and timings. Record them verbatim under `experiments/`.
5. Design the stack: compose layout, broker ops and their checks, per-run containers and jobs,
   networks. Give a verdict on "networks only", the affected rules and IDs, a migration and the
   open decisions. Give each assumption an ASM ID from ASM-25 on, marking those that network-only
   access control rests on.

## Pages planned

- `index.md` (summary and answer), `plan.md` (this page), `sources.md`
- `findings/01-inventory.md`: what becomes a container (services, drivers, plugin processes)
- `findings/02-networks.md`: Docker network facts and limits
- `findings/03-identity.md`: callers, tokens, and what networks can express
- `findings/04-processes.md`: per-run containers, jobs, the spawner, pids and descriptors
- `findings/05-who-runs-compose.md`: root's unit or a broker op
- `findings/06-web.md`: the web UI's relays, demos, VS Code, the OAuth callback
- `findings/07-paths.md`: mount sources handed to the broker
- `experiments/n1-networks.md`: the experiments of step 4
- `design.md`: the recommended stack (compose, broker ops, spawner, networks)
- `options.md`: recommendation, trade-offs, comparison with A′
- `affected-ids.md`, `migration.md`, `decisions.md`

## Status (2026-12-20)

Done: every page above is written. The answer is in [index.md](index.md).

## Update plan: the PoC engineer's verdicts on ASM-25..ASM-38 (2026-12-20)

Task: fold in the verdicts of lab/025..038 (pull request #501). No new research. Steps:

1. Set the status and experiment link of ASM-25..38 in [../assumptions.md](../assumptions.md):
   doable 26, 27, 30–33, 35, 36; not doable 28, 34; inconclusive 25, 29, 37, 38. Update the
   Feasibility lines (02 `open`, 03 and 04 `not doable`, 05 and 06 `doable`).
2. Fold each experiment's Verdict, Limits and Implications into its finding page and
   [design.md](design.md): C4 by ingress device only, with `rp_filter=1` and a peer-subnet check
   (028); the job executor's sweep (034); `br_netfilter` checked, never
   `DOCKER_IGNORE_BR_NETFILTER_ERROR`, or root's nftables bridge table (029); Engine 27 refuses the
   isolated mode (030); scale and timings (031); the broker's read-back (030, 037); the web server's
   front-bound listener (036); the reconnect window (032); liveness (033); the unit (035); the egress
   table's catch-all line (038).
3. Restate the verdict on "networks only" in [index.md](index.md), [options.md](options.md),
   [findings/03](findings/03-identity.md) and [decisions.md](decisions.md): what is now shown, what
   rests on ASM-25, -29, -37, -38, and the real-host runs as an open step for the user. Update the
   recommendation, migration and effort where they change. Record the update in
   [results.md](results.md).

Status: done (see [../log.md](../log.md)).
