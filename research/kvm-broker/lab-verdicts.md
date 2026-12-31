**Feasibility:** no assumptions

# What the lab verdicts change

The PoC engineer tested ASM-85 to ASM-93 on 2026-12-30 ([PR #602](https://github.com/ssvenb/claude-sandbox/pull/602)), and most of them again on 2026-12-31 with hardware KVM, with ASM-103 and `vmx=off` added
([PR #604](https://github.com/ssvenb/claude-sandbox/pull/604); [lab/README.md](../../lab/README.md), accessed 2026-12-31). Where they ran:

- **Real CPU, nested**: a Debian 13 VM with `-accel kvm` on an Intel CPU (Haswell), with the product installed. The broker's VMs ran inside it, one layer deeper than on the user's host. **It is no bare host**
  ([what the extra layer weakens](../../lab/kvm-host/README.md#the-machine-with-kvm)).
- **Emulated**: the same host in QEMU without KVM, about 15 times slower ([what it shows](../../lab/kvm-host/README.md#the-emulated-host)).
- **Sandbox**: the engineer's own, without KVM.

**Result: 7 doable, 1 not doable, 2 inconclusive. Shape V stands** (confidence medium): nothing it rests on was refuted, and ASM-91's failure has a remedy that held.

| ASM | Status | Seen | Not shown | Where |
|---|---|---|---|---|
| 85 | doable | 50 of 50 starts opened the device and booted; denied without the group and under Sysbox | a bare host and the user's kernel; a hang rarer than one in 50 | real CPU, nested, [056](../../lab/056-device-by-group/README.md) |
| 86 | doable | the plugin's process registered the VM's container in 5 of 5 rounds; it was gone within 1 s of the session's end (5 s emulated) | | both hosts, [057](../../lab/057-broker-starts-vm/README.md) |
| 87 | doable | SSH for 601 s over the isolated network; nobody else could connect | the agent's container had a stand-in | both hosts, [058](../../lab/058-reached-network/README.md) |
| 88 | doable | 1000 VMs, never more than 2 at once, longest wait 9 s; ranking by name let 5 run | | sandbox, [062](../../lab/062-claims-limit/README.md) |
| 89 | inconclusive | 2 GiB unchanged at 254 to 261 MB/s (sandbox); the image boots. Login 25 s after the last byte with a kernel put into the VM container's image beforehand, not the streamed file's | the login within 120 s by the image's own boot loader, as an agent's image boots: 131 to 209 s here in four settings, unmeasured on a bare host | real CPU, nested, [059](../../lab/059-streamed-image/README.md) |
| 90 | doable | hostile images refused or bounded, three cloud images pass | images other than the 15 crafted; no fuzzing | sandbox, [060](../../lab/060-hostile-images/README.md) |
| 91 | **not doable** as written | with the limit alone QEMU ended in 2 of 13 starts (3 of 4 emulated), and once after 177 s of load | why another VM ended after 83 s of load: not recorded | both hosts, [063](../../lab/063-qemu-address-limit/README.md) |
| 92 | inconclusive | the guest has a `/dev/kvm` | any nested boot. Not pursued: the user wants no nested KVM | emulated, [064](../../lab/064-nested-kvm/README.md) |
| 93 | doable | two VMs at once from one image, base unchanged; logins after 43 and 45 s, limit 60 s, **kernel started directly** | the limit through GRUB: 158 s | real CPU, nested, [061](../../lab/061-default-image-overlay/README.md) |
| 103 | doable | with `MALLOC_ARENA_MAX=1`: 10 of 10 starts, then 622 s under load | other loads; more than one disk | real CPU, nested, [073](../../lab/073-qemu-limit-one-arena/README.md) |

Without an `ASM`: with `-cpu host,vmx=off` the guest has no usable `/dev/kvm`, measured on Intel; `svm=off` on AMD was not tried ([074](../../lab/074-no-nested-kvm/README.md)).

## The crashes

**Fact.** The emulated host's kernel went down five times while VMs ran, and before at least four of these something had already gone wrong
([its crashes](../../lab/kvm-host/README.md#its-crashes)). In 103 VM starts with KVM on a real CPU **no guest hung and no kernel went down**; in 073's control, without `MALLOC_ARENA_MAX`, the memory limit ended two starts and, in a repeat, one VM under load.
**One more QEMU there ended after 83 s of load, and why was not recorded.** The limit is the likely cause (inference), but at most 5.37 of the 6 GiB were seen in use ([073](../../lab/073-qemu-limit-one-arena/README.md)). (The shared host once killed the lab's machine for want of memory; no guest caused that.)

**Inference.** This points to the emulated CPU as the cause. It does not prove it, and a fault in KVM itself is not ruled out.

**A correction.** The boot-loader failures of 2026-12-30 were not the emulated CPU's: the engineer's QEMU command gave the VM no graphics card, which Debian's GRUB needs
([why](../../lab/kvm-host/README.md#grub-needs-a-graphics-device)).

## The rerun

**Done on 2026-12-31**: 056 to 059, 061 and 063 again, 073 and 074 new. It changed ASM-85 and ASM-93 from inconclusive to doable, and decided ASM-103. ASM-89 stays inconclusive.

- **A time met there is met with a layer less**, other things equal (the engineer's inference): each access to a device costs more one layer deeper. A time missed there says nothing about a host.
- **Still open:** how long an agent's own image, which has to go through its boot loader, takes [on a bare host](findings/04-image-choice.md#booting). A run on a bare host is neither planned nor ruled out; `lab/kvm-host/on-kvm.sh` would do it.

## Changes to the plan

| Change | Why | Page |
|---|---|---|
| `MALLOC_ARENA_MAX=1` for QEMU, always with the memory limit | without it, address space reserved for threads (most likely by glibc's malloc) uses up the 2 GiB | [03](findings/03-limit.md#a-count-does-not-protect-the-memory) |
| A graphics card for each VM (`-device VGA`), or a direct start of its kernel | Debian's GRUB resets without one; the direct start alone met the time limits | [04](findings/04-image-choice.md#booting) |
| `vmx=off` on Intel | `-cpu host` alone gives the guest a `/dev/kvm` | [02](findings/02-reaching-the-vm.md#what-the-agent-loses-and-what-comes-back) |
| One broker process for each run, not for each VM | a run's own network has 13 addresses; a probe with one process for each VM used them up (073) | |
| Refuse a qcow2 with snapshots | a crafted one kept the check busy for about 24 s and passed | [04](findings/04-image-choice.md#checks-and-limits) |
| Enlarge a streamed image's disk | it keeps its own size: Debian's is 3 GiB | [04](findings/04-image-choice.md#checks-and-limits) |
| Remove the claims of closed runs while listing | they no longer count, but add up | [03](findings/03-limit.md#the-race-between-brokers) |
| Wait for the `reached` network, and find the address by its whole block | the networks are `/28`s side by side; a first probe listened on the wrong one | [02](findings/02-reaching-the-vm.md#the-path) |
