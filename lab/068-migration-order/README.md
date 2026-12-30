---
tests: []
verdict: confirmed
---

# 068: the migration in its new order, from today's installation

## Assumption

> Since `install-host.sh` now starts the stack itself, the agents' home copies must have moved before it runs.

Source: the task of 2026-12-30, point 4, on [research/compose-update/migration.md](../../research/compose-update/migration.md), which has the order as inference ("nobody has run that order"), and
[lab/041](../041-mounts-led-elsewhere/README.md) (ASM-65).

## Hypothesis

The home copies have to have moved before the new `install-host.sh` runs, since that starts the stack. With the unit disabled first, the two containers that write to them stopped, the directory renamed, and the unit's file deleted last before it, each point at which the script may be cut short can be begun again from the start. An open run keeps its home copy through the rename, since a mount is of the directory and not of its path.

## Criteria

- Confirmed: there is an order after which the units are the broker's two alone, the stack is healthy on the new images, what the volume held is in its new place, and a run that was open goes on; it can be cut short after each of its steps and run again, and run once more when all is done.
- Refuted: a step needs a unit, a timer or a drop-in; or a cut leaves a state that running it again does not repair; or the run ends.
- The control: `install-host.sh` before the home copies have moved.

## Timebox

2 hours.

<!-- results -->
## How to run

`./run.sh` (about 6 minutes, four machines side by side; `python3 run.py once|cuts|open|control` for one). Raw output: [once](results/once.log), [cuts](results/cuts.log), [open](results/open.log), [control](results/control.log). The steps as they ran: [migrate.sh](migrate.sh), the lab's and no draft of the product's. Versions and the host: [../level2](../level2/README.md). The product in the decided form, made in a copy: [decided.py](../level2/decided.py); releases and hosts: [versions.py](../level2/versions.py).

"Today's installation" is that of the default branch at `3fe72bbc`: its archive, `install-host.sh` and `install.sh`, with one line changed that says which registry, then a boot (but on the control's machine). It leaves what [043](../043-no-other-unit/README.md) lists. The stamp of the old timer was put there by hand.

## Results

**The order, each step with its reason:**

| | Step | Why here |
|---|---|---|
| 0 | fetch the new images | the one step that can fail for others' reasons, while all still runs |
| 1 | `systemctl disable --now claude-sandbox-stack.service` | from here on no boot starts the old stack over a half-moved volume. Its stop touches no container |
| 2 | stop the containers `agent` and `sandbox` | they alone of the stack have the home copies mounted |
| 3 | `state/agent/homes` to `state/homes`, one rename, where the second is not there yet, following no link | **before `install-host.sh`**, which starts the stack |
| 4 | delete the unit's file, `daemon-reload`, `reset-failed` | the file is the sign that 1 to 3 are not done: **the new `install-host.sh` refuses while it is there** |
| 5 | the new `install-host.sh --user NAME` | the broker, the files, and the stack by its last command. It takes the options from the `options.json` that today's leaves |
| 6 | unmount all below `/run/claude-sandbox-stack`, then delete it | **after 5**, below; in this order, or the deletion goes into the user's data |
| 7 | delete the timer's stamp in the user's home | anywhere |
| 8 | look that each container of the file runs | `install-host.sh` only warns |

Steps 1 to 4 run only where the unit's file is there. Lingering stays as [migration.md](../../research/compose-update/migration.md) has it: nothing in this order depends on it.

**In one go, a run open:** exit 0 after 27 s, the images fetched among it. All 12 on the new images, healthy. The run's containers keep ID and start, `run.sh`'s terminal (of the old folder) stays open with every line once and answers.
**The run keeps its home copy through the rename:** what its agent wrote afterwards lay in `state/homes`. The web UI's pages gave no answer for 15.5 s, its API for 24 s, with two other machines at work beside it. (The log's list of containers lacks `sandbox` and `agent`: Docker keeps its last 256 events alone.) Afterwards: a second `migrate.sh` changes nothing, a bugfix arrives, `./install.sh` and a new run work, a boot brings all back.

**Cut short after each step in turn, and begun again from the start each time**, on two machines. Both end as in one go.

| | A run open, **no boot in between** ([open](results/open.log)) | No run, **a boot** after the cuts at 1, 3 and 4 ([cuts](results/cuts.log)) |
|---|---|---|
| Cut after 0 or 1 | all runs on, 18 staged mounts with their 18 mount units | after the boot `web-server` alone runs, and nothing is staged any more, since `/run` is new |
| after 2, 3 or 4 | `agent` and `sandbox` are down, the ten others run; the 18 are there | the same as after the boot |
| **after 5** | the new stack runs, **the 18 are still there** | nothing was left to unmount |
| after 6, 7, 8 and the whole script last | the 18 are gone, mounts and units; from 7 on the listing has the broker's two alone | the broker's two alone from 7 on |

- **The run that was open** through all ten attempts: its containers keep ID and start. `run.sh`'s terminal stays open with every line once, and shows what came meanwhile once the sandbox service is back. A prompt is answered wherever that service runs.
- **systemd is a moment behind the unmounting:** right after step 6 it can still list some of the mount units, and then none: 14 of 18 at the first look, none 0.6 s later. A look at the units at the script's end has to wait for that.
- **A boot after a cut at 1 to 4 leaves the stack down until the script is run again**, since what the old containers mount lay under `/run`. Nothing is lost.

**The controls:**

- **`install-host.sh` before the home copies have moved** (its refusal taken out): exit 0, all healthy, and **the services see none of the home copies**; nothing says so. `migrate.sh` after it does not repair that, since `state/homes` is there by then. With the refusal it stops before it changes anything.
- **Unmounting first:** a container of the old stack that starts again meanwhile finds an empty directory of root's: `cannot start: … is not yours (owner uid 0)`, over and over.

**Units:** before, the stack's unit, its link and the mount units of the staging; after, the broker's two alone, also after the bugfix and the boot. No unit, timer or drop-in is needed anywhere.

## Verdict

Confirmed: this order works with a run open, and can be cut short after any of its steps and begun again, with a run open or with a boot in between. Point 4 of the task.

## Limits

- A stand-in host ([../level2](../level2/README.md)), not a real machine; the lab's registry, not ghcr.io, and the lab's hand in place of CI's.
- The product's decided form is the lab's patch, not the product's code. The agent's image that a run builds is a small one that counts and answers.
- **A boot with a run open is not among the cuts:** Docker's end is the run's, as today.
- The cuts of one machine follow each other, so each begins where the resumed run before it was cut, not on a fresh installation.
- **Cuts were between the steps, not inside one.** Inside `install-host.sh` they are not run; it is made to be run again.
- An installation from a clone was not migrated. Step 0 falls away there, and `./install.sh` has to build the images before the stack can start (inference).
- **The `docker-init` fault** ([070](../070-bugfix-on-older-host/README.md#docker-init)) did not come here. If it does at step 5, running the script again does not repair it: the script has to remove containers that were `Created` and never started, then give the command again. That is about 2 lines in step 8.
- Home copies on both sides, as after the wrong order, are not merged. The script should stop and say so.
- `migrate-to-stack.py` was not run before it; [043](../043-no-other-unit/README.md) did that.

## What it needs in the product

- Once, then deleted: the script. The lab's has 35 lines, with few checks of what it finds and no messages for people. So the estimate of 80 to 120 is not too low.
- `install-host.sh`: the refusal while the unit's file is there, 3 lines, which go with the script.
- **Another order than [migration.md](../../research/compose-update/migration.md) has:** the unit goes before `install-host.sh`, not after the stack is up. That settles its open question too, what the refusal goes by.
