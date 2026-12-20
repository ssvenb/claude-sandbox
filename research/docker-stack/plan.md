# Research plan: the host side as a Docker stack

Written 2026-12-20, before the research was done, so that it survives a loss of context.

## Question

What would it take to run claude-sandbox's whole host side in Docker containers ("a docker
stack"), with only layer 1, the Docker broker (`src/broker/`, root, socket-activated by systemd),
staying on the host?

These move into containers: the 7 service daemons (sandbox, agent, credentials, plugin_data,
credproxy, delegation, poll), the web UI server (`drivers/web`, `serve-oauth.py`), the
orchestrator driver, the CLI driver (`run.sh`), and the holders and job processes they spawn.

## Decision it serves

Whether to change `spec/ARCHITECTURE.md`, the requirements and (maybe) layer 1 to allow a
containerised host side, and if so which shape to use: (A) one supervisor container, (B) compose
with one container per service, or something better. The user decides. This research only
proposes.

## Constraints

- L1 (the broker) stays on the host as root and socket-activated. Any change to it is an L1
  change, which the user has to decide on.
- The user is not in the docker group (install-host.sh, broker docstring).
- Rules 15, 17 and 33 and SVC-03/04/08/38: systemd units, scopes, lingering.
- Security model (spec/SECURITY.md): long-lived secrets stay out of the agent's container. What
  crosses to the host is the boundary.
- This PR changes nothing outside `research/`.

## Criteria (in order)

1. Security: no weaker boundary than today, and no docker-group equivalent handed to the user or
   to a container.
2. Behaviour kept: sessions survive a service restart (SVC-38), jobs keep their timeouts and
   limits, and the web UI, CLI and orchestrator still work.
3. Blast radius: how many rules and requirements change, and whether L1 changes.
4. Effort and risk of the migration.
5. Operability: install, update, logs, restart.

## Method

1. Verify the 8 listed problems against the code (`src/broker`, `src/services/interface/server`,
   `install*.sh`, `drivers/*`) and the spec. Correct them and add any that are missing.
2. Use primary sources for the Docker and kernel facts (SO_PEERCRED, userns-remap, rootless,
   Sysbox, network_mode host, systemd in containers).
3. Run cheap experiments here: same-path bind mounts, SO_PEERCRED across a bind-mounted socket,
   and loopback ports under host networking.
4. Compare the options, give a recommendation, a phased migration with effort, the open
   decisions and the affected IDs.

## Pages planned

- `index.md`, `log.md`, `plan.md` (this page)
- `findings/` one page per problem (1–8)
- `experiments.md`
- `options.md` (A vs B vs better), `recommendation.md` (with the migration phases and effort)
- `affected-ids.md`
- `sources.md`

## Status (2026-12-20)

Done. Every page planned above is written. Two changes from the plan: `recommendation.md` became
[index.md](index.md) (the summary), [migration.md](migration.md) and [decisions.md](decisions.md),
and a ninth findings page lists the problems the first read missed. The answer:
[index.md](index.md).
