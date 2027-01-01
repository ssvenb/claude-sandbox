---
tests: [ASM-92]
verdict: inconclusive
---

# 064: a user of the guest has KVM in there

## Assumption

> In a VM started as in ASM-85 with `-cpu host` on the user's host (itself a virtual machine), a user of the guest opens the guest's `/dev/kvm` and boots a Debian cloud image with `-accel kvm` to a login within 120 s. Refuted if the device is missing, or the boot takes longer or fails.

Source: [ASM-92](../../research/assumptions.md), page [research/kvm-broker/findings/02-reaching-the-vm.md](../../research/kvm-broker/findings/02-reaching-the-vm.md).

## Hypothesis

In a Debian VM as 061's, a user of the group `kvm` opens the guest's `/dev/kvm` and boots a Debian cloud image with `-accel kvm` to a login within 120 s, on the user's host, which is itself a VM.

## Criteria

- **Confirmed:** that, on the user's host.
- **Refuted:** there: no device, or a boot that fails or takes longer.
- **Inconclusive:** what was run could not decide a part of it.

## Timebox

1 hour.

## Setup and versions

[probe.py](probe.py) on the [emulated host](../kvm-host/README.md#the-emulated-host), on 2026-12-30: a Debian 13 guest as [061](../061-default-image-overlay/README.md#setup-and-versions)'s with 1.5 GiB; QEMU is installed in it by `apt-get`, its user `agent`
put into the group `kvm`; first the lab's tiny guest, then Debian's cloud image is to boot in there.

## Run it

**On the user's host: `./run.sh`** (`./run.sh tiny` for the tiny guest alone).

## Results (observed)

[results/emulated-cut-short-1.log](results/emulated-cut-short-1.log): the guest has `/dev/kvm`, `0660 root:kvm`, by `kvm_amd` of Debian's cloud kernel, with nesting on in there too. QEMU was installed. The tiny guest was started in it at 19:02:54 and
**gave no result in the 8 minutes** until the emulated host reset itself, soon after 19:11:08 ([its records](../kvm-host/results/timeline.log)). [The second try](results/emulated-try-2.log) did not start: a container of the first still had its name. No third was made, since it could not have decided the assumption.

## Verdict

**Inconclusive.** The device is there; that a user of the guest opens it and boots a guest with it was **not** seen, nor its time; the one that was tried hung or was very slow. The assumption is about the user's host, an Intel machine that is itself a virtual one, which nothing here stands for.

## Limits

All of it: another CPU maker's virtualization, emulated, at a depth at which the emulator failed.

## Implications (inference)

- Debian's cloud kernel has KVM, so the default image needs no other kernel for this.
- Nested KVM should stay the off-by-default switch that the page recommends, and not be promised as the way back to raw QEMU flags until `./run.sh` has passed on the user's host.
