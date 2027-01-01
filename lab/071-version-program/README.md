---
tests: [ASM-101]
verdict: confirmed
---

# 071: CI's program that works out the version

## Assumption

> CI's program, with stand-ins for `gh` and the registry, gives over a made-up history: a minor for a change of each entry of the list in page 10, a bugfix for a change of any other file that an image or the archive holds, none for one that neither holds, `0.1.0` where there is no release yet, the major or the minor that `VERSION` says once that is ahead; the right version after a release that failed, whose changes it still counts; and after a run cut short at each of its steps the next run leaves the four images at one release with `X.Y` at it. Refuted if a change of the list goes out as a bugfix, or an exact tag of a finished release is moved.

Source: [ASM-101](../../research/assumptions.md), page
[research/compose-update/findings/08-release-numbers.md](../../research/compose-update/findings/08-release-numbers.md).

## Hypothesis

`git diff` between the last release and the commit, a list of patterns, the images' digests and one line of `VERSION` are enough, and an order of tags, release, moving tags can be cut short anywhere.

## Criteria

- Confirmed: over a made-up history each version is the one expected, no exact tag of a finished release is ever moved, and after a cut at each step the next run ends with the four images at one release and `X.Y` at it.
- Refuted: a change of the list goes out as a bugfix, or an exact tag of a finished release is moved.

## Timebox

2 hours.

<!-- results -->
## How to run

`./run.sh` (about 5 minutes, three parts side by side). Raw output: [every_file](results/every_file.log), [history](results/history.log), [cuts](results/cuts.log).

The program is [release.py](release.py), a prototype. Real: git, this repository's files at `3fe72bbc` in the decided form ([decided.py](../level2/decided.py)), `docker buildx imagetools` against a `registry:2`, and what each image is built from, by the product's own code.
Stand-ins: `gh`, and the images, which are manifests with the digest of their inputs and no layers.

## Results

- **Each file alone**, all 2062: 39 make a minor, 442 a bugfix, 1581 nothing, as the list written down a second time and the contents of images and archive say. None is wrong.
- **A made-up history** of 37 steps, each with the version expected: no release yet (the release `archive` of today is none) gives `0.1.0`; a page about it, a test or CI's code gives none; eight bugfixes; a minor for each entry of the list; the weekly build; `VERSION` raising minor and major.
- **What a failed release leaves out the next one counts:** a change of the list whose release failed, then a push with a bugfix's change alone, gives the minor.
- **An older commit's run** that comes late makes none.
- **Cut short before each of the nine writes** of a bugfix and of a minor, followed by the same job again or by the next push, 36 cases: always one release at the end with the four images at it and `X.Y` too. No exact tag of a finished release ever moved.

**Two things that the program needs and page 08 does not say:**

- **`--no-renames`** for `git diff`. By default git names a moved file by its new place alone, and a contract moved out of the list would go out as a bugfix.
- **The archive is compared by what it holds at both commits**, not by the changed paths: a manifest that is deleted is in no list of today's files.

**Seen, and left as it is:** a minor cut short between its GitHub release and its tag `X.Y` leaves an archive whose tag is not there (one of the four, or all) until the next run of CI. `install-host.sh` then warns with Docker's `not found`, and what ran goes on (inference, from [075](../075-main-tag/README.md) (d)). Running the failed job again repairs it.

## Verdict

Confirmed.

## Limits

- **GitHub is a stand-in.** What `gh release` does with a tag, a draft, `--latest`, and the workflow's permissions and `concurrency` is ASM-96, untested.
- The jobs' kinds have no file of their own yet; an empty `src/interfaces/driver/host/kinds.py` stands for it.
- Two jobs at once were not run.
- It ran before the last change of `decided.py` (where the web server's dependencies are written), which is inside `src/broker/stack.py` and changes no path.

## What it needs in the product

`release.py` has 89 lines, its head included. It comes in place of `publish`, `held` and `digests` in `archive.py` (93) and most of `unpushed` (14); the workflow gets about 5 more. **So CI gets shorter by about 10 to 15 lines, not by the 45 that [page 08](../../research/compose-update/findings/08-release-numbers.md) estimates**, before the prototype is written more tightly. Its tests are not counted.
