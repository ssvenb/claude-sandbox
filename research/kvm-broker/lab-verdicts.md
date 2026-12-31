**Feasibility:** no assumptions

# What the lab verdicts change

The PoC engineer tested ASM-85 to ASM-93 on 2026-12-30 ([PR #602](https://github.com/ssvenb/claude-sandbox/pull/602), [lab/README.md](../../lab/README.md), accessed 2026-12-30).
None of these ran with hardware KVM. "Emulated" is a Debian 13 host in QEMU without KVM, with the product installed, about 15 times slower than a real one
([what it shows and what not](../../lab/kvm-host/README.md#the-emulated-host)). "Sandbox" is the engineer's own, without KVM.

**Result: 4 doable, 1 not doable, 4 inconclusive. Shape V stands** (confidence medium, unchanged): nothing it rests on was refuted, and ASM-91's failure has a remedy. But no VM should be relied on before [the rerun](#the-rerun)'s verdicts.

| ASM | Status | Seen | Not shown | Where |
|---|---|---|---|---|
| 85 | inconclusive | the device opened in 20 of 20 starts, by the group alone, through the unchanged broker | ten boots in a row, reliably: 19 of 20 booted, one guest hung for about 11 minutes | emulated, [056](../../lab/056-device-by-group/README.md) |
| 86 | doable | the plugin's process registered the VM's container in 5 of 5 rounds; it was gone within 5 s of the session's end | real speed | emulated, [057](../../lab/057-broker-starts-vm/README.md) |
| 87 | doable | SSH for 601 s over the isolated network; six others could not connect | real speed; the agent's container had a stand-in | emulated, [058](../../lab/058-reached-network/README.md) |
| 88 | doable | 1000 VMs, never more than 2 at once, longest wait 9 s; ranking by name let 5 run | | sandbox, [062](../../lab/062-claims-limit/README.md) |
| 89 | inconclusive | 2 GiB unchanged at 254 to 261 MB/s (sandbox); the image boots with the broker's seed (emulated) | the login within 120 s: it took 133 s, emulated | both, [059](../../lab/059-streamed-image/README.md) |
| 90 | doable | hostile images refused or bounded, three cloud images pass | images other than the 15 crafted; no fuzzing | sandbox, [060](../../lab/060-hostile-images/README.md) |
| 91 | **not doable** as written | QEMU ended in 3 of 4 starts. With `MALLOC_ARENA_MAX=1` it held for 611 s of load, **in one run** | that the remedy holds reliably: ASM-103 | emulated, [063](../../lab/063-qemu-address-limit/README.md) |
| 92 | inconclusive | the guest has a `/dev/kvm` | any nested boot. Not pursued: the user wants no nested KVM | emulated, [064](../../lab/064-nested-kvm/README.md) |
| 93 | inconclusive | two VMs at once from one image, base unchanged | the login within 60 s: it took 144 and 153 s, emulated | emulated, [061](../../lab/061-default-image-overlay/README.md) |

## The crashes

**Fact.** The emulated host's kernel went down five times while VMs ran, and before at least four of these something had already gone wrong
([its crashes](../../lab/kvm-host/README.md#its-crashes)). **The cause is unknown.** The emulated CPU is the first suspect, but a fault in KVM itself, which a guest could set off, is not ruled out.

## The rerun

**Under way (2026-12-31).** The sandboxes now have hardware acceleration on KVM, and the PoC engineer runs these again with it: ASM-85, ASM-89, ASM-91 and ASM-93, and ASM-86 and ASM-87 at real speed. A run on a bare host
is neither planned nor ruled out. **The statuses here and in [assumptions.md](../assumptions.md) are those of the experiments merged with #602**; the new verdicts follow in a later update.

It can settle the time limits, and whether guests boot reliably. If the crashes do not come back without the emulated CPU, that points to the emulator (inference); it does not prove it.

## Changes to the plan

| Change | Why | Page |
|---|---|---|
| `MALLOC_ARENA_MAX=1` for QEMU | without it, address space reserved for threads (most likely by glibc's malloc) uses up the 2 GiB | [03](findings/03-limit.md#a-count-does-not-protect-the-memory) |
| Refuse a qcow2 with snapshots | a crafted one kept the check busy for about 24 s and passed | [04](findings/04-image-choice.md#checks-and-limits) |
| Enlarge a streamed image's disk | it keeps its own size: Debian's is 3 GiB | [04](findings/04-image-choice.md#checks-and-limits) |
| Remove the claims of closed runs while listing | they no longer count, but add up | [03](findings/03-limit.md#the-race-between-brokers) |
| Wait for the `reached` network, and find the address by its whole block | the networks are `/28`s side by side; a first probe listened on the wrong one | [02](findings/02-reaching-the-vm.md#the-path) |
