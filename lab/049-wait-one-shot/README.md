---
tests: []
verdict: refuted
---

# 049: `up --wait` beside a one-shot container needs Compose 5.8.1, not 5.7.1

## Assumption

> `up --wait` beside a one-shot container needs Compose 5.8.1 (docker/compose#14523) rather than the proposed minimum of 5.7.1.

Source: the open point that the reviewer of the research left, given with the task of 2026-12-30. The minimum: [research/compose-update/findings/02-mechanisms.md](../../research/compose-update/findings/02-mechanisms.md).

## Hypothesis

docker/compose#14523 changed how `--wait` and `service_completed_successfully` count several replicas of one service. The stack has one of each, so 5.7.1 behaves as 5.8.1 does.

## Criteria

- Confirmed (5.8.1 is needed): 5.7.1 ends with another status than 5.8.1, or too early, for a one-shot container as the stack would have it.
- Refuted (5.7.1 is enough): both behave the same for it.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 1 minute). Raw output: [results/run.log](results/run.log). Compose 5.7.0, 5.7.1, 5.7.2, 5.8.0 and 5.8.1 from its GitHub releases, their checksums compared.

## Results

| | 5.7.0 to 5.8.0 | 5.8.1 |
|---|---|---|
| one one-shot container, another depends on it | exit 0 | exit 0 |
| one that nobody depends on | exit 0 | exit 0 |
| one that fails | exit 1, and says which | the same |
| **two replicas** of it, the second slower | exit 0, but the other starts **before** the second has ended | waits for both |

docker/compose#14523 is the last row alone. The older report of status 1 beside a one-shot container (docker/compose#10596) did not show in any of the five.

## Verdict

Refuted: **5.7.1 is enough.** #14523 concerns several replicas of a service, which the stack does not have.

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

Nothing goes or comes. The stack needs no one-shot container at level 2 ([040](../040-stack-from-compose/README.md)), so the question falls away with it.
