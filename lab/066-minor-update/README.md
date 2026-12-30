---
tests: [ASM-94]
verdict: confirmed
---

# 066: a minor update: the new archive's `install-host.sh` alone

## Assumption

> On a stand-in host with the real stack on one minor, whose compose file names the four images by its tag (`1.4`), and with a run open: `install-host.sh` of the next minor's archive, one image changed in it, writes the file with `1.5` and ends with `docker compose up -d`, after which every container of the stack has been made anew once and all are healthy, the run's containers keep ID and start, its output has every line once and a prompt is answered; run again it makes none anew; and at a first installation, without options, it starts none and does not fail. Refuted if a container of the stack stays down, or the run ends or loses output.

Source: [ASM-94](../../research/assumptions.md), page
[research/compose-update/findings/09-version-on-host.md](../../research/compose-update/findings/09-version-on-host.md).

## Hypothesis

Another tag at every image is another definition, so all 12 containers are made anew at once. The run's containers are none of the project's, and the sandbox service takes them back as it did when it alone was replaced. The options of `install.sh` have to be put beside the new file by root's program before the command, or it would bring the stack up without them.

## Criteria

- Confirmed: every container of the stack is another one, once, and healthy; the run's containers keep ID and start, its output has every line once and a prompt is answered; `install-host.sh` again makes none anew; at a first installation it starts none and does not fail; afterwards a bugfix of the older minor changes nothing here and one of the new minor arrives; the units are the broker's two after each step.
- Refuted: a container stays down, or the run ends or loses output, or the older minor's bugfix arrives.
- Recorded besides, with no yes or no: what is down for how long.

## Timebox

1 hour.

<!-- results -->
## How to run

`./run.sh` (about 3 minutes; the times are of a run with no other host beside it). Raw output: [results/run.log](results/run.log). Versions and the host: [../level2](../level2/README.md). The product in the decided form, made in a copy: [decided.py](../level2/decided.py); releases and hosts: [versions.py](../level2/versions.py).

## Results

**`0.1.1` to `0.2.0` by `sudo claude-sandbox-0.2.0/install-host.sh --user nina`, and nothing else.** `0.2.0` has another image of `services`, and a compose file with a variable more for `jobs`.

- Exit 0. All 12 containers made anew once, all healthy, the variable is there, the web UI is published where it was.
- **The run goes on:** its three containers keep ID and start, `run.sh`'s terminal stays open with every line once, a prompt typed into it is answered.
- The same again: nothing made anew. `./install.sh` of the new folder, for `run.sh`: nothing made anew.
- **A first installation:** it starts no container, says so, and ends with 0.
- **After it:** `0.1.2` with all four images others changes nothing here, exit 0 and no word about it. `0.2.1` arrives by the command.
- **Going back** by the `0.1.0` archive's `install-host.sh` brought `0.1`'s newest bugfix, the run going on. Nothing had been stored by the newer one that the older cannot read, since both are of the same code.
- **Units** after each step: the broker's two alone.

**What is down, for how long** (seconds from the command's start; the images are fetched and the broker is set up first, while all still runs):

| | Ended at | Started at | Down | Healthy at |
|---|---|---|---|---|
| `sandbox` | 2.4 | 6.9 | 4.6 | 8.4 |
| `jobs` | 2.2 | 5.3 | 3.1 | 15.4 |
| `web` | 2.4 | 9.9 | 7.5 | 11.2 |
| the eight others | 2.2 to 3.1 | 6.1 to 14.1 | 3.8 to 11.0 | at 15.3 the last |
| `web-server`, the last | 4.5 | 15.2 | 10.7 | 16.3 |

- The web UI's pages: no answer for 10.8 s. Its API: for 13.2 s. A run goes on by itself meanwhile, but nobody reaches it from outside.
- The time is Compose's: it stops all, then starts one after the other. With two more machines at work beside it, the migration's exchange took longer ([068](../068-migration-order/README.md)).
- To compare, `0.1.1` before it, which changes `services` alone: the sandbox service 1.5 s down.

## Verdict

Confirmed, point 2 of the task with it.

## Limits

- A stand-in host ([../level2](../level2/README.md)), not a real machine; the lab's registry, not ghcr.io, and the lab's hand in place of CI's.
- The product's decided form is the lab's patch, not the product's code. The agent's image that a run builds is a small one that counts and answers.
- The `docker-init` fault of [050](../050-main-tag/README.md) did not come here. It came once in [070](../070-bugfix-on-older-host/README.md#docker-init), which says what helps. A minor makes all containers anew, so it is where the fault has the most chances.
- A minor that takes a container away was not run. The lab's `install-host.sh` says `--remove-orphans`, without which Compose leaves such a container running (inference). The plain command does not say it, and need not: a bugfix has no new file.

## What it needs in the product

**One thing that the research did not have.** `install.sh`'s options (the port, `--skip`, the sign-in) and the digests of root's files have to be written for the new file before the command: a driver's command line is the file's, with the options behind it.
So `install-host.sh` calls root's program first (`stack.py write`), which reads the kept `options.json` and writes `options.yml` and `.env` beside the file, or answers that there are none yet. That is the answer to "a first installation" too: no other sign is needed.

| | Lines |
|---|---|
| `install-host.sh`: the unit goes (25), the two files, `write`, the command and what is said where it fails come | −28, +17 |
| `stack.py`: `write` | about +10, in the balance |
