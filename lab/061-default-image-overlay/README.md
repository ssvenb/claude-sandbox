---
tests: [ASM-93]
verdict: inconclusive
---

# 061: a VM boots from an overlay over a base file in the container image's own layer

## Assumption

> A VM whose disk is a qcow2 overlay in a volume from `plugin_volume`, over a base image that is a file in the container image's own layer, boots in a container run as `<uid>:<kvm gid>` without capabilities, takes an SSH login within 60 s of the container's start, and leaves the base file unchanged; two such VMs run at once from the one image.

Source: [ASM-93](../../research/assumptions.md), page [research/kvm-broker/findings/04-image-choice.md](../../research/kvm-broker/findings/04-image-choice.md).

## Hypothesis

Two VMs at once from one image, each with a qcow2 overlay in a volume of `plugin_volume`, as `<uid>:<kvm gid>` without capabilities, take an SSH login within 60 s of their container's start; the base file has the same SHA-256 after both have written.

## Criteria

- **Confirmed:** both log in within 60 s on a machine with KVM, keep disks of their own and leave the base as it was.
- **Refuted:** one does not boot, is later than that, or the base is changed.
- **Inconclusive:** what was run could not decide a part of it.

## Timebox

1 hour.

## Setup and versions

The [emulated host](../kvm-host/README.md#the-emulated-host), on 2026-12-30, as [056](../056-device-by-group/README.md#setup-and-versions). Debian 13 genericcloud 20261217 (342 MB) is a file of the image's layer. [vm.py](../kvm-host/vm.py) makes the overlay
(20 GiB) and the `CIDATA` seed, and starts QEMU 10.0 with the whole chain named and `backing: null` below the base. SSH goes from the agent's stand-in through the relay in the plugin's process. On the emulated host each guest has one CPU and 1 GiB,
and **QEMU starts the image's own kernel, not GRUB**, which the emulated SVM does not survive ([why](../kvm-host/README.md#its-crashes)).

## Run it

`./run.sh` on a host with KVM and the sandbox, or `../kvm-host/emulated.sh run 061-default-image-overlay`.

## Results (observed, [results/emulated.log](results/emulated.log))

| | VM 1 | VM 2 |
|---|---|---|
| SSH login, strict host key checking, after the container's start | 152.8 s | 143.6 s |
| `systemd-detect-virt`; cloud-init | `kvm`; done | `kvm`; done |
| the root file system | grown to 20 GiB | the same |
| each keeps what it wrote | yes | yes |
| the container: user, capabilities | `1000:992`, none | the same |
| the base file's SHA-256, after both have written; writing beside it | as before; denied | as before; denied |
| the overlay on the volume | 30 MB | 31 MB |

An earlier run failed by a fault of the probe (no `/etc/passwd` entry for `ssh` in the agent's stand-in), and others ended with the emulated host's crashes; both VMs had booted in the first.

## Verdict

**Inconclusive for the 60 s alone.** Everything else of the assumption was seen to hold. The time cannot be judged on a machine about 15 times slower: it waits for `./run.sh` on a host with KVM.

## Limits

Besides the time: the boot by GRUB, two CPUs and 4 GiB for each VM were not tried in a container of the product's.

## Implications (inference)

The default image can be built as the page says: no copy, about 30 MB for each fresh VM, and no container can change the base. On this evidence, 60 s is likely on a real host, but that is a guess.
