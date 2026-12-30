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

**Two runs before it were cut short because the emulated host's own kernel went down** ([the first](results/emulated-cut-short-1.log) after 8 of 8 starts, with other guests beside it; [the second](results/emulated-cut-short-2.log) after 1 of 1). In no run did a start
fail to open the device. See [the emulated host's crashes](../kvm-host/README.md#its-crashes).

## Verdict

**Confirmed**, on an emulated host: neither the broker nor the sandbox service was changed, and neither refuses the container.

## Limits

- Not the user's host: another CPU maker's KVM module (`kvm_amd`, not `kvm_intel`), and no real CPU. Who may open the device is decided by Docker, runc and the file's mode, which are the real ones here.
- `docker` on is a registered container with a Docker daemon under Sysbox, not a whole run with an agent.
- The crashes have no proven cause. If they were not the emulator's fault, they would be a guest bringing a host's kernel down, so **the run on a real host should be made before the design is relied on**.

## Implications (inference)

The design's first condition holds, with no ACL, no udev rule and no change to root's part. The second control says why the ACL would have been needed: under Sysbox the group is not mapped.
