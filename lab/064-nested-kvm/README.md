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

## Results

Not written yet: the runs are under way.
