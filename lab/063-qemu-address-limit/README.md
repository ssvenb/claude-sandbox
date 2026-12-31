---
tests: [ASM-91]
verdict: refuted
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

## Setup and versions

The [emulated host](../kvm-host/README.md#the-emulated-host), on 2026-12-30, 5 GB of memory; QEMU 10.0 with KVM, a Debian 13 guest as [061](../061-default-image-overlay/README.md#setup-and-versions)'s with 4 GiB and one CPU. [probe.py](probe.py) reads QEMU's
address space from `/proc` about once a second. After the login 40 processes of the guest read its disk at once.
The load then fills 900 MiB of the guest's memory again and again, reads it back twice and compares, writes 200 MiB to the disk and keeps the CPU busy.

## Run it

`./run.sh [SECONDS] [MIB]` on a host with KVM and the sandbox (600 s and 3000 MiB without), or `../kvm-host/emulated.sh run 063-qemu-address-limit 600 900`.

## Results (observed)

| `RLIMIT_AS` | Outcome | Largest address space seen | Real memory | Threads |
|---|---|---|---|---|
| guest + 2 GiB, first run ([log](results/emulated-first.log)) | **QEMU ends in the guest's boot** | not read | | |
| guest + 2 GiB, try 1 ([log](results/emulated.log)) | **ends** | 5.12 GiB | 0.48 GiB | 15 |
| try 2 | **ends** | 5.95 GiB | 0.48 GiB | 28 |
| try 3 | up | 5.52 GiB | 0.54 GiB | 20 |
| none | up | 5.92 GiB | 0.55 GiB | 26 |
| **guest + 2 GiB, `MALLOC_ARENA_MAX=1`** | **up, then 611 s of load** | **4.44 GiB** | 1.57 GiB | 21 |

- Each time QEMU ended with `qemu_thread_create: Resource temporarily unavailable`.
- With the one change, memory read back as written, and QEMU was **refused 3 GiB more** by its control socket (`cannot set up guest memory`) while the guest went on.
- Control: with no allowance (4 GiB) QEMU does not start.

### With KVM on a real CPU (2026-12-31)

On [the machine with KVM](../kvm-host/README.md#the-machine-with-kvm), two CPUs for the guest:

| `RLIMIT_AS` = guest + 2 GiB, no other setting | Outcome |
|---|---|
| this probe ([log](results/kvm-vm.log)) | up in 3 of 3 starts; the 10 minutes of load were not run that way here |
| [073](../073-qemu-limit-one-arena/README.md)'s control ([log](../073-qemu-limit-one-arena/results/kvm-vm-plain.log)) | **2 of 10 starts ended** (`failed to allocate memory for stack: Cannot allocate memory`, address space 6.00 GiB); the tenth VM ended after 83 s of load, its reason not recorded; **in a repeat a VM ended after 177 s of load by the limit** |

## Verdict

**Refuted as written**, on the emulated host (3 of 4 starts ended) and with KVM on a real CPU (2 of 13 starts, and one VM under load; a second VM ended under load for a reason not recorded). On the real CPU, a guest with nested KVM, it happens less often, but it happens. That it was no bare host does not weaken it: QEMU's address space is spent
by its threads, not by the CPU.
With `MALLOC_ARENA_MAX=1` the same limit holds: [073](../073-qemu-limit-one-arena/README.md).

## Limits

- The number of threads at a moment depends on timing, which emulation changes, so how often it fails may differ on a real host. That it can does not hang on speed: without a limit QEMU took 5.92 of the 6 GiB.
- "Seen" is a sample each second: the peak just before an end is missed.
- On the emulated host: one CPU, one disk, 900 MiB of 4 GiB filled, one run with the change.

## Implications (inference)

- The cause is most likely glibc's malloc, which reserves address space (64 MiB or more) for each thread that allocates, and QEMU starts a thread for each disk request in flight. That space is no memory.
- **Set `MALLOC_ARENA_MAX=1` for QEMU and keep the 2 GiB.** The bound then has about 1.5 GiB to spare. A limit of memory on the container (cgroup) would measure the right thing, but needs a change to the Docker broker.
- A limit that is hit ends the VM, with the agent's work in it: the VM's log should say why.
