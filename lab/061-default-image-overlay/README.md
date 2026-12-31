---
tests: [ASM-93]
verdict: confirmed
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
and **QEMU starts the image's own kernel, not GRUB** ([why](../kvm-host/README.md#grub-needs-a-graphics-device)).

## Run it

`./run.sh` on a host with KVM and the sandbox, or `../kvm-host/emulated.sh run 061-default-image-overlay`: by GRUB. **`LAB_DIRECT=1 ./run.sh` is the way that the verdict rests on**: QEMU starts the default image's own kernel, which the image's build takes out of it ([Dockerfile](../kvm-host/image/Dockerfile)). The logs of 2026-12-31:

| Log | Command |
|---|---|
| `kvm-vm-direct.log` | `KVM=1 LAB_DIRECT=1 LAB_LOG=kvm-vm-direct.log ../kvm-host/emulated.sh run 061-default-image-overlay` |
| `kvm-vm.log` | `KVM=1 LAB_SLOW=6 ../kvm-host/emulated.sh run 061-default-image-overlay`: it waits six times as long, and **makes the probe's check of the 60 s a remark, no FAIL** |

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

### With KVM on a real CPU (2026-12-31)

On [the machine with KVM](../kvm-host/README.md#the-machine-with-kvm), two CPUs for each VM, both VMs at once:

| How the VM boots | Login after the container's start | |
|---|---|---|
| the image's kernel, started by QEMU, quietly ([log](results/kvm-vm-direct.log)) | **42.9 s, 44.6 s** | under 60 s |
| the same again, by `LAB_DIRECT=1 ./run.sh` inside the machine, from an image built anew ([log](results/kvm-vm-run-sh-direct.log)) | **37.1 s, 32.4 s** | under |
| GRUB, with a VGA device ([log](results/kvm-vm.log)) | 157.6 s, 157.6 s | over |
| GRUB without a graphics device ([log](results/kvm-vm-without-vga.log)) | never: GRUB resets the machine | the probe's fault |

Everything else held each time: disks of their own, the base file as it was.
**The same boot one layer less deep:** the machine with KVM is itself a VM at the depth that a broker's VM has on the user's host. By GRUB, cloud-init and its first boot it had SSH up **23.7 s** after its QEMU started ([log](../kvm-host/results/one-level-up.log)).

## Verdict

**Confirmed**, with the image's kernel started directly, in a guest with nested KVM on a real CPU. That weakens the result in the safe direction: the extra layer makes each access to a device cost far more, so a time that is met there is met on a host with one layer less, other things equal.
**By GRUB the 60 s were not met here**, and nothing was decided about them: only the 23.7 s above say that a host should meet them.

## Limits

One CPU model; 1 GiB for each VM, not 4; other work ran on the machine. The 23.7 s are of Debian's generic image with six CPUs, without the start of a container.

## Implications (inference)

The default image can be built as the page says: no copy, about 30 MB for each fresh VM, and no container can change the base. The VM needs a graphics device (`-device VGA`) to boot by GRUB, though nobody looks at it; or the broker starts the default image's kernel itself, which is also the faster way.
