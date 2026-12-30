---
tests: [ASM-91]
verdict: inconclusive
---

# 063: QEMU with KVM works under `RLIMIT_AS` of the guest's memory plus 2 GiB, and gets no more

## Assumption

> QEMU with KVM and a 4 GiB guest runs for 10 minutes under load with `RLIMIT_AS` set to the guest's memory plus 2 GiB, and is ended or refused memory beyond that. Refuted if it does not start or fails under load with that allowance.

Source: [ASM-91](../../research/assumptions.md), page [research/kvm-broker/findings/03-limit.md](../../research/kvm-broker/findings/03-limit.md).

## Hypothesis

A 4 GiB guest starts under 6 GiB of address space, runs 10 minutes under load on memory, disk and both CPUs, and QEMU is refused 3 GiB more when its control socket asks for them, the guest going on; with no allowance it does not start.

## Criteria

- **Confirmed:** all of that.
- **Refuted:** it does not start, or fails under load.
- **Inconclusive:** what was run could not decide a part of it.

## Timebox

1 hour.

## Results

Not written yet: the runs are under way.
