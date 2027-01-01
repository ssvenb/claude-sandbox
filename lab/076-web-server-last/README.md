---
tests: [ASM-80]
verdict: confirmed
---

# 076: the web server's container starts last, and the command is run again once its address is there

## Assumption

> With the web server's container depending (`depends_on`) on every other container of the stack, a first `docker compose up -d`, and one to a release with another `services` and `web-server` image, while its published address is not there, leave every other container running and healthy and the web server's alone down; the same command, once the address is there, starts it and makes no other anew. Refuted if another container is down, or the command does not bring it.

Source: [ASM-80](../../research/assumptions.md), page
[research/compose-update/findings/07-late-address.md](../../research/compose-update/findings/07-late-address.md).

## Hypothesis

Compose starts a container only after those it depends on, so the web server's error comes when there is no other start left to cancel ([046](../046-late-address/README.md) had 8 containers down).

## Criteria

- Confirmed: at a first start, at an update and after a boot without the address the web server's container alone is not running, the 11 others are healthy, and [units.py](../level2/units.py) finds the broker's two units alone; the command, once the address is there, brings the web UI, no other container having another ID or start.
- Refuted: another container is down, the command does not bring it, or a unit, a loop or the sysctl is needed.

## Timebox

45 minutes.

## How to run

`./run.sh` (about 3 minutes). Raw output: [results/run.log](results/run.log). Versions and the host: [../level2](../level2/README.md); the tag and the file on disk: [tags.py](../level2/tags.py). **The broker's loop for a late address is taken out** of the host's copy, so nothing but the command can bring the container.

## Results

| Address away | The command | Down | Then the address, and the command again |
|---|---|---|---|
| a first start | exit 1 | the web server's alone (`created`) | exit 0 in 1 to 2 s, the web UI answers 200, no other container touched |
| an update of `services` and `web-server`, three times | exit 1 | the same, each time | the same, each time |
| a boot | none was run | the same (`exited`) | the same |

- The error's last line names the address and the port: `failed to bind host port 10.99.99.9:8787/tcp: cannot assign requested address`.
- The command run again while the address is still away: exit 1, no container touched.
- **After a boot nothing brings the web UI by itself**: 25 s after the address had come the container was still down. The command does.
- An update that leaves the web server's image as it is, the address gone while it runs: exit 0, it goes on, neither made anew nor restarted.
- The port taken by another program: the same place, `address already in use`, the 11 others healthy.
- The units after each: the broker's two alone.
- **A driver left out by `--skip`.** Where it is left out as today (`!reset null`), a list that names it stops Compose: `service "web-server" depends on undefined service "orchestrator"`, `required: false` or not. So the list is to name only what this installation has. Left out by a profile, one list with `required: false` does for every machine.

## Verdict

Confirmed: first start, update, boot, and units.

## Limits

A stand-in host ([../level2](../level2/README.md)), the address on its loopback device in place of a VPN's. Only a web UI published at an address: with the Google sign-in the published container is another one, at every address of the machine.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate.

| | What | Lines |
|---|---|---|
| Goes | `missing`, `waits`, `follow` in `stack.py` (9, 10, 17), counted in [046](../046-late-address/README.md) already | 36 |
| Goes | the broker's loop: `follow_stack` and its thread | 12 |
| Comes | the published container's `depends_on`: every other container that this installation has, written where its port is today (`with_options`). Not in `drivers/web/driver.json`: a driver would name another's containers | about 4 |

The dependency is to be the plain one (`service_started`). With `service_healthy` a stack that is partly down can block its own start: [075](../075-main-tag/README.md), part `waits`.
