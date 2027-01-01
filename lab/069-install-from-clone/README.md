---
tests: [ASM-97]
verdict: confirmed
---

# 069: an installation from a clone, whose images are built on the machine

## Assumption

> From a clone, `install-host.sh` writes a compose file with the bare names of the images, `install.sh` builds them and brings the stack up healthy; `git pull` and `install.sh` after a change of one image make that image's containers alone anew; and neither these nor a plain `docker compose up -d` asks a registry for one of the four images. Refuted if one is asked for, or a container stays down.

Source: [ASM-97](../../research/assumptions.md), page
[research/compose-update/findings/09-version-on-host.md](../../research/compose-update/findings/09-version-on-host.md).

## Hypothesis

A clone lacks the archive's file with the version. By that the file names the bare images with `pull_policy: never`, and `install.sh` builds them.

## Criteria

- Confirmed: the file has the four bare names; `install.sh` builds them and all is healthy; `git pull` and `install.sh` after a change of one image make its containers alone anew; the plain command works with no network at all.
- Refuted: a registry is asked for one of the four, or a container stays down.

## Timebox

1.5 hours.

<!-- results -->
## How to run

`./run.sh` (about 5 minutes). Raw output: [results/run.log](results/run.log). Versions and the host: [../level2](../level2/README.md). The product in the decided form, made in a copy: [decided.py](../level2/decided.py); releases and hosts: [versions.py](../level2/versions.py).

## Results

- **What names the images:** `install-host.sh` of a clone finds no file `release`, which only an archive has, and writes the four bare names (`claude-sandbox-services` …) with `pull_policy: never`. It starts nothing at a first installation.
- **`./install.sh`** builds the four and brings all 12 up healthy (65 s).
- **An update:** `git pull` and `./install.sh`, the drivers' image having other code: it alone is built, and `sweep`, `orchestrator` and `web` alone are made anew. Again: nothing. A run that was open goes on.
- **The same commands work:** `sudo docker compose -f /etc/claude-sandbox/compose.yml up -d` and `sudo ./install-host.sh` make none anew.
- **No registry is asked for the four:** with no way out of the machine at all the plain command ends with 0, also where it has to make a missing container. Docker pulled none of them from `install.sh` on (its list of pulls has none but the lab's own last one, the control).
- **Units** after each: the broker's two alone.

## Verdict

Confirmed, point 5 of the task with it.

## Limits

- A stand-in host ([../level2](../level2/README.md)), not a real machine; the lab's registry, not ghcr.io, and the lab's hand in place of CI's.
- The product's decided form is the lab's patch, not the product's code. The agent's image that a run builds is a small one that counts and answers.
- The clone's `Dockerfile`, of which a run's agent image is built, is the lab's small one.
- The builds' base images come from their registries, as today.
- A machine that goes from an archive to a clone, or back, was not run.

## What it needs in the product

One condition in `render`: no version, bare names and `never` (in the 3 lines of [065](../065-bugfix-update/README.md)); and the same sign in `installer.py` for "build them" (−1 +1).

**A clash of names to avoid:** [page 08](../../research/compose-update/findings/08-release-numbers.md) puts a file `VERSION` (the least next version) into the repository, so a clone has it too. The archive's own version needs another name; here it is `release`, in place of `images.json`.
