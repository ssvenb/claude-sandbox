---
tests: []
verdict: confirmed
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

## Setup and versions

[the machine with KVM](../kvm-host/README.md#the-machine-with-kvm), on 2026-12-31, whose own `kvm_intel` has nesting on: two Debian 13 guests from one image, QEMU 10.0.13. Everything is tried as root of the guest ([probe.py](probe.py)).

## Run it

`./run.sh` on a host with KVM and the sandbox; it takes `vmx` or `svm`, whichever the CPU has.

## Results (observed, [results/kvm-vm.log](results/kvm-vm.log))

| In the guest | `-cpu host` (control) | `-cpu host,vmx=off` |
|---|---|---|
| the flag `vmx` | there | **none** |
| `modprobe kvm_intel` | loads | `Operation not supported` |
| `/dev/kvm` | there; `KVM_CREATE_VM` works | **none** |
| a node 10:232 made by hand | `KVM_CREATE_VM` works | `No such device` |
| `IA32_FEATURE_CONTROL` | `0x100005`: VMX allowed | `0x100001`: not allowed |
| `IA32_VMX_BASIC` | readable | the read faults |

QEMU printed no warning, and the VM boots as without it.

## Verdict

**Confirmed on Intel.** It was measured in a guest with nested KVM on a real CPU. That does not weaken it: KVM and QEMU of the machine in between hide the feature from the guest, as those of a host would.

## Limits

- **`svm=off` on AMD was not tried**: there was no such CPU.
- What was tried is what root does with the kernel's own means. No program of its own tried to run `VMXON` in the guest's kernel; the two registers say that it would fault.

## Implications (inference)

`-cpu host,vmx=off` does what the user wants, on this CPU. The program that starts QEMU has to choose the flag by the host's CPU, and the plugin's own check at the start can look for it.
