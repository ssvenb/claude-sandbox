---
tests: [ASM-56]
verdict: confirmed
---

# 046: the broker starts the web server once its address is there

## Assumption

> With the web server published at an address that is not there at the boot, the broker, which starts the container that is there (`docker start`), has it running within 60 s of the address's coming, no other container of the stack having another ID or start time. Refuted if it stays down or another is touched.

Source: [ASM-56](../../research/assumptions.md), page
[research/compose-update/findings/03-boot-and-restart.md](../../research/compose-update/findings/03-boot-and-restart.md).

## Hypothesis

Docker leaves the web server down with an error that names the address. The broker's loop, which looks every 20 s, starts that container when the address has come, and nothing else.

## Criteria

- Confirmed: running within 60 s of the address's coming, every other container with the same ID and start; also after Docker's restart; a container that somebody stopped by hand is left alone.
- Refuted: it stays down, another container is touched, or a unit or timer is needed.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 5 minutes). Raw output: [results/run.log](results/run.log).

## Results

- **A boot without the address:** Docker leaves the web server `exited`, with `failed to bind host port … cannot assign requested address`. All others run. The broker's loop had it running 20 s after the address came; no other container had another ID or start.
- **Stopped by hand:** the loop left it alone.
- No unit or timer takes part.
- **Beside the assumption, a fault: an update while the address is away takes the stack down.** Compose stops at the web server's error and leaves 8 containers, the sandbox service among them, created and not started. They were still down 45 s later, and after the address had come. The first `up` does the same. Today `stack.py` leaves out the web server alone.
- **A simpler way, tried:** `net.ipv4.ip_nonlocal_bind=1`, one line in a file of `/etc/sysctl.d`. Docker then publishes at an address that is not there yet. An update without the address: exit 0, all healthy. A boot without it, the broker stopped: all healthy, and the web UI answered 1 s after the address came.

## Verdict

Confirmed as stated: the broker's loop does it after a boot. But the assumption does not cover an update while the address is away.

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

| | What | Lines |
|---|---|---|
| Goes | `waits`, `missing`, `follow` in `stack.py` | 36 |
| Comes, with the loop | `start_late` in the broker, and something for an update without the address | 13 and more |
| Comes, with the sysctl | one file of one line, written by `install-host.sh` only where an address is given; the loop goes too (`follow_stack`, 14 lines) | about 3 |

**For the user's decision:** the sysctl in place of the loop. It is less code and also covers the update. Its price: any program of the machine may then bind an address that the machine does not have. "Do without" would mean: after a boot, run the command again once the VPN is up.
