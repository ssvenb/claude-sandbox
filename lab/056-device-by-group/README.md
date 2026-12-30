---
tests: [ASM-85]
verdict: inconclusive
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

## Results

Not written yet: the runs are under way.
