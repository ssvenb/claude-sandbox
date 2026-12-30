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

## Results

Not written yet: the runs are under way.
