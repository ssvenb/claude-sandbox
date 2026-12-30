---
tests: [ASM-58]
verdict: confirmed
---

# 044: an update leaves a running session alone and changes only what differs

## Assumption

> With a session running, `sudo docker compose -f /etc/claude-sandbox/compose.yml up -d` to a release in which one image has changed makes anew the containers of that image alone, and the session's agent, its run's containers and its conversation go on, with a prompt answered afterwards. Refuted if another container has a new ID, or the session ends or loses output.

Source: [ASM-58](../../research/assumptions.md), page
[research/compose-update/options.md](../../research/compose-update/options.md).

## Hypothesis

Each image is named by digest, so the one command makes anew the containers of the changed image alone. The run's containers are not Compose's, and the services take the run back.

## Criteria

- Confirmed: for a change of each of the stack's four images, one at a time, only that image's containers have new IDs; the run's containers keep ID and start; its output has every line once; a prompt is answered with the conversation before it. The same command with nothing new changes nothing.
- Refuted: another container has a new ID, or the session ends or loses output.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 1 minute). Raw output: [results/run.log](results/run.log).

## Results

One run open all the while, its agent printing a numbered line each half second. Each release changes one image.

| Changed | Made anew |
|---|---|
| nothing | none |
| `services` | the seven services |
| `drivers` | `sweep`, `orchestrator`, `web` |
| `runs` | `jobs` |
| `web-server` | `web-server` |

Each time the run's three containers kept their ID and start, its output had every line once, and a prompt was answered with all prompts before it. The four updates took 2 to 8 s each, and all was healthy about 2 s later.

## Verdict

Confirmed.

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

| | What | Lines |
|---|---|---|
| Goes | the digest labels' computation at each `up` (`tree`, `digest`, part of `mount`) | in 040's count |
| Goes | handing over the archive's `images.json` | about 10, in 045's count |
| Stays | `install.sh`'s `up` and its wait until ready, for a first installation, a changed option and a clone | 15 |
| Comes | the digests of the secrets in `.env`, written when one changes | about 10, in 040's count |

**For the user's decision: old images.** Nothing removes the images of the release before; today `install.sh` does (`tidy`, 12 lines). Simplest: do without, and run `docker image prune -f` now and then; tried apart, it removes an image that was fetched by digest and runs nowhere. Next: the broker does it, about 15 lines.
