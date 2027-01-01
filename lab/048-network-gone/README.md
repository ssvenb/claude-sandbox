---
tests: [ASM-60]
verdict: confirmed
---

# 048: a run that ends while a container of the stack is stopped leaves none that `up` cannot start

## Assumption

> Where a run ends while a container of the stack that is on its networks is stopped, at any moment of 50 tries, a plain `docker compose up -d` starts that container. Refuted if one try ends with `network … not found`.

Source: [ASM-60](../../research/assumptions.md), page
[research/compose-update/findings/02-mechanisms.md](../../research/compose-update/findings/02-mechanisms.md).

## Hypothesis

The broker has every member leave a run's network before it removes it (NET-07), a stopped one too, so no container keeps a network that is gone.

## Criteria

- Confirmed: in 50 tries, with the run's end at another moment around the stop each time, a plain `up -d` ends with 0 and the container runs.
- Refuted: one try ends with `network … not found`.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 8 minutes: 51 tries on three hosts, then four long ones). Raw output: [results/run.log](results/run.log), [results/long.log](results/long.log).

## Results

- 51 tries, the run's end between 2.5 s before and 1.5 s after the stop of one of its networks' seven members: **none failed**. In 27 the networks were gone before `up`, and the stopped container named none of them any more. In 24 they were still there, as the run's end was waiting for the service that was down.
- Therefore four more, with the service down until the networks went: `agent` 33 s, `plugin-data` 33 s, `credproxy` 63 s, `credentials` 33 s. Each time the container named none of them, and `up` ended with 0.
- **Why** (code): the broker's `network.remove` asks for members that do not run too, and has each leave first (`src/broker/sandbox_api.py`).
- Not tried: a container that is just starting as the network goes, which `stranded()` guards against today.

## Verdict

Confirmed.

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

| | What | Lines |
|---|---|---|
| Goes | `stranded()` and its call | 9, in 047's count |
| Comes | nothing. Should it ever happen, `up -d --force-recreate` helps | 0 |
