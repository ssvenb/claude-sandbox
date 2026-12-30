---
tests: [ASM-59]
verdict: confirmed
---

# 047: Sysbox installs in between, and the stack comes back from a snapshot

## Assumption

> With a snapshot (`docker compose config`) taken and the stack's containers removed, Sysbox's package installs and Docker restarts; `up` from the snapshot then has every container healthy, and the next usual command for the same release makes none anew. Refuted if the package refuses or a container is made anew.

Source: [ASM-59](../../research/assumptions.md), page
[research/compose-update/findings/03-boot-and-restart.md](../../research/compose-update/findings/03-boot-and-restart.md).

## Hypothesis

The snapshot (`docker compose config`) has the whole release in it, so the stack comes back from it without the registry, and Compose finds the same configuration afterwards.

## Criteria

- Confirmed: Sysbox's real package installs once the containers are removed, `up` from the snapshot has every container healthy, and the usual command makes none anew.
- Refuted: the package refuses, or a container is made anew.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 3 minutes). Raw output: [results/run.log](results/run.log).

## Results

- Sysbox 0.7.1's real package refuses beside the running stack, so the containers have to go for it.
- With a snapshot taken and the containers removed it installs. `up` from the snapshot, the registry out of reach: exit 0 after 13 s, 12 healthy. The usual command afterwards made none anew.
- **Without a snapshot**, by the usual command: exit 0 after 10 s, 12 healthy. It needs the registry and brings the newest release.
- **Cut short in between** (containers removed, then a boot): none comes back by itself. The usual command brings all 12. Today the unit does that.
- For the build cache Docker is only restarted. Its containers come back by themselves ([042](../042-boot-without-unit/README.md)), so nothing has to be removed for it.

## Verdict

Confirmed.

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

| | What | Lines |
|---|---|---|
| Goes | `make_way`, `back`, `strangers`, `stopped`, `systemctl`, `rid`, `cleared`, `stranded`, the checks of ports, all of `stack.py` | 114 |
| Goes | the build cache's need for it (`configure-build-cache.sh`) | about 5 |
| Comes, with a snapshot | write it, remove, bring up from it with the profiles named, delete it, notice one left behind | about 25 |
| Comes, without | `docker compose … rm --stop --force`, the package, the usual command | about 5 |

**For the user's decision:** do without the snapshot. Sysbox is installed once on a machine, and a newer release at that moment does no harm. `install-host.sh` should then say the command where it was cut short.
