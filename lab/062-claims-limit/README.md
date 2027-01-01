---
tests: [ASM-88]
verdict: confirmed
---

# 062: claims put, listed and withdrawn never let more VMs run than the limit

## Assumption

> With claims put, listed and withdrawn as the page says, 10 processes with tokens of 10 runs that ask 100 times each for a VM, each held for 0.1 s, at a limit of 2 never hold more than 2 at once, every one gets a VM within 60 s when it asks again, and the claims of a killed process's run stop counting within 60 s after that run closed. Refuted by one moment with 3 holders. No KVM is needed.

Source: [ASM-88](../../research/assumptions.md), page [research/kvm-broker/findings/03-limit.md](../../research/kvm-broker/findings/03-limit.md).

## Hypothesis

Over the real plugin data service, 10 processes with the tokens of 10 runs, 100 VMs each held 0.1 s, at a limit of 2: never 3 at once by a clock they share, every one gets its VM within 60 s, and two killed holders' claims stop counting within 60 s. Ranking the claims by name instead, which the page calls wrong, does exceed the limit: else the test sees nothing.

## Criteria

- **Confirmed:** all of that.
- **Refuted:** one moment with 3 holders, or a wait over 60 s.
- **Inconclusive:** what was run could not decide a part of it.

This head was written after the first trial runs, not before them; hypothesis and criteria are the assumption's own.

## Timebox

1 hour.

Used: about 30 minutes.

## Setup and versions

No KVM and no Docker. The repository's own plugin data service (`src/`, commit `64abd992`), started as it is as a process of this sandbox, with a `HOME` and a key of the lab's; Python 3.13.5, kernel 6.8.0-163, 8 CPUs, on 2026-12-30.
[claims.py](claims.py) speaks its wire anew ([cs.py](../kvm-host/cs.py)). Each of 10 processes opens and holds a run of its own and makes its claims with a plugin's token of that run. The witness is independent of the claims: each process notes on
the machine's one monotonic clock when it began and ended to hold a VM.

## Run it

`./run.sh`: about 2 minutes, after `./install.sh --yes --dev --no-launchers`, where no stack has port 17813.

## Results (observed, [results/run.log](results/run.log))

| | VMs given | Most at once | Longest wait | Refusals before a VM |
|---|---|---|---|---|
| **The page's way**, 10 × 100 | 1000 of 1000, in 63 s | **2**, no moment over | **9.07 s** (median 0.01, 99 %: 5.53) | 743 |
| Control: claims ranked by name, 10 × 20 | 200 of 200 | **5**, 34 moments over 2 | 7.59 s | 68 |

Two holders killed with SIGKILL, three times: a third run's claim was let through **9.2 to 9.3 s** later. Their entries stay, but no longer count, as `runs()` says that their runs are closed.

## Verdict

**Confirmed.** Never 3 at once, no wait near 60 s, a killed run's claims stop counting within 10 s.

## Limits

- One machine, one service process, 10 brokers. The waits hang on the random pauses in `up()`, which are ours: the page names none.
- The order is by luck: the process that has just given a VM back often gets the next (median 0.01 s, longest 9 s).

## Implications (inference)

- The page's scheme can be built as written, and ranking by name must not be.
- A claim that a killed run leaves is never removed by itself. It counts no more, but the entries add up, so a broker should remove those of closed runs as it lists them.
