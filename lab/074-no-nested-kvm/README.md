---
tests: []
verdict: inconclusive
---

# 074: a guest without the CPU's virtualization flag has no usable `/dev/kvm`

## Assumption

> a guest started so [QEMU with the CPU's virtualization flag off: `vmx=off` on Intel, `svm=off` on AMD] really has no usable /dev/kvm

Source: the task, from the wiki's reviewer: the user wants no nested KVM in the broker's guests.

## Hypothesis

In a Debian VM with `-cpu host,vmx=off`, root finds no `vmx` flag, cannot load `kvm_intel`, has no `/dev/kvm`, and can make no VM by a node of the device made by hand, while the same VM with `-cpu host` can.

## Criteria

- **Confirmed:** all of that, on the CPU maker's flag that the machine has.
- **Refuted:** the guest without the flag makes a VM with KVM, or the control has no KVM either and so shows nothing.
- **Inconclusive:** what was run could not decide a part of it.

## Timebox

30 minutes.

RESULTS
