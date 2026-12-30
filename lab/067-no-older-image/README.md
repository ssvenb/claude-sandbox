---
tests: [ASM-95]
verdict: confirmed
---

# 067: no older image comes back, by `install.sh` or by a new run

## Assumption

> After the update of ASM-94, with an `install.sh` that hands over no images and asks for `--pull missing`, and a broker that takes the runs' image from the `jobs` container: a changed option given to `install.sh` of the new release and then to that of the older one's folder, and a new run, leave no container of the stack or of the run on an image of the older minor, and fetch no newer bugfix that the registry has. Refuted if one is, if one is fetched, or if the older `install.sh` changes the compose file.

Source: [ASM-95](../../research/assumptions.md), page
[research/compose-update/findings/09-version-on-host.md](../../research/compose-update/findings/09-version-on-host.md).

## Hypothesis

What brought them back in lab/050 (e) was the archive's list of digests. With none handed over, `install.sh` of whatever folder only says options, and the images are the file's.

## Criteria

- Confirmed: after a bugfix, and after a minor, a changed option by the new folder's `install.sh` and by the older one's, and a new run, leave no container of the stack or of the run on an older image, fetch no newer one, and leave root's file as it is.
- Refuted: one is on an older image, one is fetched, or the file is another.

## Timebox

1 hour.

<!-- results -->
## How to run

`./run.sh` (about 4 minutes). Raw output: [results/run.log](results/run.log). Versions and the host: [../level2](../level2/README.md). The product in the decided form, made in a copy: [decided.py](../level2/decided.py); releases and hosts: [versions.py](../level2/versions.py).

## Results

Each time a newer bugfix with four other images is in the registry and not fetched.

| After | `install.sh --port N` of | The images then | Requests to the registry | Root's file |
|---|---|---|---|---|
| the bugfix `0.1.1` | the folder `0.1.1` | `0.1.1` | 0 | as before |
| | the older folder `0.1.0` | `0.1.1` | 0 | as before |
| the minor `0.2.0` | the folder `0.2.0` | `0.2.0` | 0 | as before |
| | the older folder `0.1.1` | `0.2.0` | 0 | as before |

- The option takes effect each time: the web UI answers at the new port.
- **A new run** after each: its own container and its executor are of the image that `jobs` runs, not an older and not a newer one.
- **`--skip orchestrator`:** 11 containers, and the plain command does not bring it back. The web server's list of whom it waits for has to be among the options for that, not in the file ([051](../051-web-server-last/README.md)).
- **Units** after each: the broker's two alone.

**Where a minor counts the template's version up** (`x-claude-sandbox-version`, STK-09), `install.sh` of an older folder refuses and touches nothing. **What it then advises is wrong:** to run the *older* folder's `install-host.sh`, which would bring the older minor back ([066](../066-minor-update/README.md)).

```
install.sh: the sandbox's containers are set up from another version of src/broker/compose.yml (version 13) than this checkout's (12): have the host set up as root, then run ./install.sh again:
   run: sudo /home/nina/claude-sandbox-0.1.1/install-host.sh --user nina
```

## Verdict

Confirmed, point 3 of the task with it.

## Limits

- A stand-in host ([../level2](../level2/README.md)), not a real machine; the lab's registry, not ghcr.io, and the lab's hand in place of CI's.
- The product's decided form is the lab's patch, not the product's code. The agent's image that a run builds is a small one that counts and answers.

## What it needs in the product

- As [050](../050-main-tag/README.md) (e) had it, and enough: no digests handed over (−12 +1 in `src/orchestration/host/stack.py`), a clone told by the missing file with the version (−1 +1), `--pull missing` in `stack.py`, the runs' image from the `jobs` container (−2 +2 in the broker).
- **For the user's decision, the wrong advice.** Simplest (inference): leave the version check to clones, as [page 10](../../research/compose-update/findings/10-interfaces.md) says it is needed there alone; an archive's older `install.sh` then works as in the table. Or a sentence that says "the newest archive" (0 lines more). A comparison of the versions would be logic that nothing else needs.
