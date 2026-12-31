---
tests: [ASM-103]
verdict: inconclusive
---

# 073: with one malloc arena, QEMU starts ten times and works under `RLIMIT_AS` of the guest plus 2 GiB

## Assumption

> With hardware KVM, not an emulated CPU, QEMU with a guest of 4 GiB and 2 CPUs, `RLIMIT_AS` set to the guest's memory plus 2 GiB and `MALLOC_ARENA_MAX=1`, starts ten times in a row, each time with 40 readers of the guest's disk at once after the login, and then runs for 10 minutes under load. Refuted if one start or the load ends QEMU.

Source: [ASM-103](../../research/assumptions.md), page [research/kvm-broker/findings/03-limit.md](../../research/kvm-broker/findings/03-limit.md). It follows from [063](../063-qemu-address-limit/README.md), where the same limit without `MALLOC_ARENA_MAX` ended QEMU.

## Hypothesis

Ten VMs, one after another, each take a login and are still up after 40 readers of their disk at once; the tenth then runs 600 s under load on memory, disk and both CPUs, its memory read back as written.

## Criteria

- **Confirmed:** ten of ten, then the load, and no QEMU ends.
- **Refuted:** one start or the load ends QEMU.
- **Inconclusive:** what was run could not decide a part of it.

## Timebox

1 hour.

RESULTS
