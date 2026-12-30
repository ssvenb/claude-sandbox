---
tests: [ASM-55]
verdict: confirmed
---

# 042: the stack comes up after a boot and after Docker's restart without a unit of ours

## Assumption

> On a host with systemd, with the stack of ASM-54 and without `claude-sandbox-stack.service`, every container of the stack is healthy within 120 s of a reboot without a login, the sandbox service's with the broker's socket in `/run/claude-sandbox`; the same after `systemctl restart docker`. Refuted if one stays down or needs a command.

Source: [ASM-55](../../research/assumptions.md), page
[research/compose-update/findings/03-boot-and-restart.md](../../research/compose-update/findings/03-boot-and-restart.md).

## Hypothesis

The broker's socket unit makes `/run/claude-sandbox` before Docker starts, all other mounts are on disk, so `unless-stopped` brings every container back. The alternative, expected to lose: the same containers with one mount staged under `/run`, as today.

## Criteria

- Confirmed: after each of several boots, nobody logged in, every container is healthy within 120 s and the sandbox service reaches the broker, with no command given; the same after `systemctl restart docker`.
- Refuted: a container stays down, or a command or a unit other than the broker's is needed.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` runs both; `./run.sh quick` leaves out the virtual machine. Raw output: [results/run.log](results/run.log), [results/vm.log](results/vm.log).

## Results

**Stand-in host, 5 boots** (the third as by a power cut): the same 12 containers healthy 7 to 9 s after each start, nobody logged in or lingering, no command given. The broker's socket was up about 4 s before Docker, and the sandbox's container reached it each time.

**`systemctl restart docker`:** all healthy after 2 s. An open run ends with it, as Docker has no live-restore here; a new one works.

**The alternative**, a container with a mount staged under `/run`: `Exited`, `no such file or directory`, and Docker does not try again.

**A virtual machine with its own kernel** (6.12.122, QEMU, emulated) and `systemctl reboot`: another boot ID, and all 12 containers, the same as before, started 35 s after the kernel. Nobody logged in for 6 minutes; the first login found them all healthy.
When exactly each became healthy was not recorded, so the 120 s are shown on the stand-in host alone. A run started afterwards answered. The broker's socket was up 29 s before Docker.

## Verdict

Confirmed.

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine. The virtual machine is emulated, so its times say nothing of a real one's.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

| | What | Lines |
|---|---|---|
| Goes | `claude-sandbox-stack.service` and what writes and enables it in `install-host.sh` | about 25 |
| Goes | `stack.py up` as a program for a boot | in 040's count |
| Comes | nothing: `restart: unless-stopped` is there already | 0 |

What changes for the user: a container stopped by hand stays stopped after a boot.
