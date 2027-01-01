---
tests: [ASM-85]
verdict: confirmed
---

# 056: a registered container opens `/dev/kvm` by the device's group and QEMU boots a guest

## Assumption

> On a host whose `/dev/kvm` is `0660 root:kvm`, a container that a plugin starts with `register_container`, `features: ["kvm"]`, `unprivileged` and `user` `<uid>:<the gid runtime.info answers>`, opens `/dev/kvm` and boots a guest with `qemu-system-x86_64 -accel kvm`, ten times in a row, also while a run with `docker` on is under Sysbox beside it. Refuted if the broker or the sandbox service refuses the container, or any of the ten starts cannot open the device.

Source: [ASM-85](../../research/assumptions.md), page [research/kvm-broker/findings/01-device-and-container.md](../../research/kvm-broker/findings/01-device-and-container.md).

## Hypothesis

All ten containers that the plugin registers open the device and boot a guest whose own kernel says that it runs under KVM, while a container with a Docker daemon runs under Sysbox. Without the group, and under Sysbox (#588), the device does not open: else the group is not what lets them in.

## Criteria

- **Confirmed:** ten of ten boot; the broker and the sandbox service, unchanged, take the container; both controls are denied.
- **Refuted:** the container is refused, or one of the ten cannot open the device.
- **Inconclusive:** what was run could not decide a part of it.

This head was written after the first trial runs, not before them; hypothesis and criteria are the assumption's own.

## Timebox

1 hour, and 1 hour for the emulated host.

## Setup and versions

The [emulated host](../kvm-host/README.md#the-emulated-host), on 2026-12-30: Debian 13, kernel 6.12.122 with its own `kvm_amd`, `/dev/kvm` `0660 root:992`, Docker 29.10.2, Sysbox 0.7.2, the product of commit `3fe72bbc` by its own installers.
[probe.py](probe.py) opens a run and calls `runtime.info`, `image.build` and `register_container` with the token of its plugin. The guest is Alpine's kernel 6.12.123 with busybox: it says whether it detects KVM, and ends.

## Run it

`./run.sh` on a host with KVM and the sandbox, or `../kvm-host/emulated.sh run 056-device-by-group`.

## Results (observed, [results/emulated.log](results/emulated.log))

| | Outcome |
|---|---|
| Ten containers, `features: ["kvm"]`, `unprivileged`, user `1000:992` | **10 of 10** opened the device and booted a guest that detects KVM; a Docker daemon under `sysbox-runc` ran beside all ten |
| What Docker made of it | runtime `runc`, all capabilities dropped (`CapEff` and `CapBnd` 0), `no-new-privileges`, seccomp on, no added group, no network, the host's user namespace |
| Control: user `1000:1000`, without the group | `Permission denied` |
| Control: the same feature under Sysbox, user `1000:992` | the device is `65534:65534`, `Permission denied`: #588 |

**That was the third run. The two before it did not get to ten**, and between the second and the third the emulated host's `kvm_amd` was set to `vgif=0`:

| Run | Starts that booted | Then |
|---|---|---|
| [1](results/emulated-cut-short-1.log) | 8 of 8 | the host's kernel went down, with guests of other probes beside it |
| [2](results/emulated-cut-short-2.log) | **1 of 2** | **start 2 hung**: its guest ran on KVM (the kernel's line for it is of 4 s after its start), said nothing more for about 11 minutes, and then the host's kernel panicked |
| [3](results/emulated.log) | 10 of 10 | |

So 19 of 20 starts booted. In all 20 the device was opened: in the hung one KVM ran the guest's CPU. How the host itself fared in those 11 minutes: [its crashes](../kvm-host/README.md#its-crashes).

### With KVM on a real CPU (2026-12-31)

The same probe on [the machine with KVM](../kvm-host/README.md#the-machine-with-kvm), five times:

| Run | Starts that booted | A start took |
|---|---|---|
| [1](results/kvm-vm.log) | 10 of 10 | 4.6 to 8.4 s |
| [2](results/kvm-vm-2.log), [3](results/kvm-vm-3.log), [4](results/kvm-vm-4.log), [5](results/kvm-vm-5.log) | 10 of 10 each | 4.7 to 22.9 s, half of them under 5.5 s |

**50 of 50, no hang, and no kernel went down.** Both controls were denied each time, as on the emulated host.

## Verdict

**Confirmed**, on a real CPU, in a guest with nested KVM. It was inconclusive after the emulated host alone.

- That it was no bare host does not weaken who may open the device: Docker, runc, Sysbox and the file's mode decide that, and they were the real ones.
- It weakens little that the guest boots reliably: one layer more makes KVM's work harder, not easier. But the kernel that ran these guests was Debian's 6.12 in our machine, not the one of the user's host.

## Limits

- The hang and the crashes of the emulated host did not come back in 50 starts. That speaks for the emulator as their cause; it does not prove it, and a hang as rare as one in 50 could have been missed.
- One CPU model (Haswell, `kvm_intel`). `docker` on is a registered container with a Docker daemon under Sysbox, not a whole run with an agent.

## Implications (inference)

The design's first condition holds, with no ACL, no udev rule and no change to root's part. The second control says why the ACL would have been needed: under Sysbox the group is not mapped.
