---
tests: [ASM-90]
verdict: confirmed
---

# 060: the checks before QEMU starts refuse or bound hostile images and pass cloud images

## Assumption

> The checks of the page, run before QEMU starts, refuse a qcow2 with a backing file, one with an external data file and one whose virtual size is over the limit, and end `qemu-img info` on a crafted image that uses much memory or CPU time within 30 s and 2 GiB, while the Debian, Ubuntu and Fedora cloud images pass. Refuted if any crafted image has a file of the container read that is not the image, or a cloud image is refused.

Source: [ASM-90](../../research/assumptions.md), page [research/kvm-broker/findings/04-image-choice.md](../../research/kvm-broker/findings/04-image-choice.md).

## Hypothesis

[check.py](check.py), the page's checks 3 and 4, refuses a backing file (three kinds), an external data file and a virtual size over 20 GiB; whatever else is crafted, it ends within 30 s and 2 GiB and, by `strace`, no other file is opened; Debian's, Ubuntu's and Fedora's cloud images pass.

## Criteria

- **Confirmed:** all of that, and the attacks are real: without the check QEMU reads the other file.
- **Refuted:** a crafted image has another file read, or goes past the bounds, or a cloud image is refused.
- **Inconclusive:** what was run could not decide a part of it.

This head was written after the first trial runs, not before them; hypothesis and criteria are the assumption's own.

## Timebox

1 hour.

Used: about 40 minutes.

## Setup and versions

Docker alone, no KVM and no product. `qemu-img` 10.0.13 of Debian 13 in a container without a network ([Dockerfile](Dockerfile), base pinned), kernel 6.8.0-163, on 2026-12-30. [attack.py](attack.py) crafts the images, runs [check.py](check.py) on each under `strace`,
and measures time and peak memory. Cloud images by checksum: Debian 13 genericcloud 20261217, Ubuntu 24.04 20261215, Fedora 43 1.6.

## Run it

`./run.sh`: 1.5 GB to fetch, then about 2 minutes.

## Results (observed, [results/run.log](results/run.log))

| Image | Outcome |
|---|---|
| backing file by name, by `json:`, in a version 2 header | refused by the header |
| external data file; the same with its feature bit off but the name left in | refused by the header; by the second look at `qemu-img info`'s answer |
| virtual size of 21 GiB, of 1 PiB | refused, over 20 GiB |
| L1 table or refcount table too large, bitmap directory too large | `qemu-img` refuses it at once |
| the largest L1 table QEMU takes | passes, 0.2 s, 39 MiB |
| **65536 snapshots** | **passes, after about 24 s of CPU time and 350 MiB** |
| **65535 snapshots over a hole of 1 TiB** | **ended by the limit of 30 s** |
| a vmdk that names a file; a qcow2 cut short | refused by the header |
| a qcow2 with a backing file, taken as raw because it was said to be | passes; its bytes are the header, no file is followed |
| Debian, Ubuntu, Fedora | pass, 0.1 s |

For no image was another file opened. **Controls:** without the check QEMU's block layer returns the other file's content for each of the three tried (two backing files, one data file). Stand-ins for `qemu-img` that use memory, CPU time or time without end were ended:
memory at 2 GiB at once, the others after 30.1 s.

## Verdict

**Confirmed**, for the images crafted here.

## Limits

- 15 crafted images are not every one, and no fuzzing was done. None made `qemu-img` go to 2 GiB; that this limit holds is shown by a stand-in alone.
- One trial's expectation was changed after the first run: that 65536 snapshots would be refused. The assumption asks for an end within the bounds, which holds.
- The checks of size and time while receiving (the page's 1) are not part of this; the sum before any parsing (2) is in [059](../059-streamed-image/README.md).

## Implications (inference)

- The checks can be built as written, with one more line: **refuse a qcow2 whose header counts any snapshot** (offset 60). It is the only way found to use up much time, QEMU reads the same table again as it starts, and none of the three cloud images has one.
- The second look at `qemu-img info`'s answer is worth keeping: it caught what the header check let through.
