---
tests: [ASM-103]
verdict: confirmed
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

## Setup and versions

[the machine with KVM](../kvm-host/README.md#the-machine-with-kvm), on 2026-12-31, with 6 GiB: QEMU 10.0.13 in a registered container as [061](../061-default-image-overlay/README.md)'s, a Debian 13 guest of 4 GiB and 2 CPUs, its kernel started directly. [probe.py](probe.py) reads QEMU's address space about twice a second, and its limit and
`MALLOC_ARENA_MAX` from the running process. Each round of the load fills 2500 MiB of the guest's memory, reads it back twice and compares, writes 500 MiB to the disk, and has 40 readers on it, with both CPUs busy.

## Run it

`./run.sh [STARTS] [SECONDS] [MIB] [plain]` on a host with KVM and the sandbox; as run here, `KVM=1 LAB_DIRECT=1 LAB_SLOW=3 ../kvm-host/emulated.sh run 073-qemu-limit-one-arena 10 600 2500`. `plain` is the control.

## Results (observed)

| | `MALLOC_ARENA_MAX=1` ([log](results/kvm-vm.log)) | Control: without it ([log](results/kvm-vm-plain.log)) |
|---|---|---|
| starts, each with 40 readers after the login | **10 of 10** | 8 of 10: starts 1 and 6 ended in the boot, `Cannot allocate memory` |
| the load | **622 s, 10 rounds, memory as written** | QEMU ended after 83 s |
| largest address space, of 6 GiB | 4.34 to 4.53 GiB; under load 4.86 GiB, with 70 threads | 4.96 to 6.00 GiB; before its end under load 5.37 GiB seen |

- [A first run](results/kvm-vm-cut-short.log) had 7 of 7 starts, and then ended by a fault of the probe: it put a plugin's process for each VM on one run's own network, which has 13 addresses.
- Why the control's last QEMU ended was not recorded; the limit is the likely cause. The machine had not run out of memory, and its kernel had nothing to say. **In [a repeat](results/kvm-vm-plain-2.log)** (`1 600 2500 plain`) one VM ended after 177 s of load, and there the limit is the cause by QEMU's
  own last words: `qemu_thread_create: Resource temporarily unavailable`, at 5.97 of 6 GiB.

## Verdict

**Confirmed**, in a guest with nested KVM on a real CPU. That does not weaken it: what is counted is QEMU's address space, which its threads take, whatever CPU is below. How many requests are in flight at once does depend on speed; with 70 threads, the most seen, 1.1 GiB of the 2 were left.

## Limits

- One disk, one kind of load, 2500 MiB of the guest's 4 GiB filled, 10 minutes.
- The bound is on address space. It ends QEMU where it is hit, with the agent's work.

## Implications (inference)

- Start QEMU with `MALLOC_ARENA_MAX=1` and `RLIMIT_AS` of the guest's memory plus 2 GiB. The one without the other must not be built.
- A run's own network has 13 addresses. A broker that starts one process for each VM would use them up; one for each run does not.
