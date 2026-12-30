---
tests: [ASM-102]
verdict: confirmed
---

# 070: real images of a later push on the older host's part

## Assumption

> The real images of `3fe72bbc`, which the rule calls a bugfix, run on a stand-in host with the host's part (compose file, broker) and `run.sh` of `0935e14b`: all containers are healthy, a run begun before the exchange goes on and answers a prompt, and `run.sh` of the older folder starts another. Refuted if a container is down, or a run or `run.sh` fails with an error that names an op.

Source: [ASM-102](../../research/assumptions.md), page
[research/compose-update/findings/10-interfaces.md](../../research/compose-update/findings/10-interfaces.md).

## Hypothesis

By the rule (page 10) nothing that host and containers share has changed between the two commits, so the newer images find what they need.

## Criteria

- Confirmed: all containers healthy after the exchange, the run begun before it goes on and answers, `run.sh` of the older folder starts another.
- Refuted: a container is down, or a run or `run.sh` fails with an error that names an op.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 4 minutes). Raw output: [results/run.log](results/run.log). Versions and the host: [../level2](../level2/README.md). The product in the decided form, made in a copy: [decided.py](../level2/decided.py); releases and hosts: [versions.py](../level2/versions.py).

## Results

- **By the rule a bugfix:** 64 files differ between `0935e14b` and `3fe72bbc`, none of the list of page 10.
- `0.1.0` here is the host's part and the real images of `0935e14b` (the web server's is of an earlier commit, as the tag `main` was then). `0.1.1` is the four real images of `3fe72bbc`.
- **The exchange** by the plain command: all 12 healthy, and the services say `version 3fe72bbc865a`. The run begun before goes on, its terminal open, every line once, a prompt answered by the older executor with the newer services.
- **`run.sh` of the older folder** starts another run, which answers; `--sweep-runs`, `--export FILE` and `--import FILE` end with 0.
- **No line of an error**, a traceback or an unknown op in the journal of the services, the drivers and the broker.
- **Units:** the broker's two alone.

<a id="docker-init"></a>
## The `docker-init` fault came again, and what helps is known now

In one of the runs of this experiment, **at a first start** and before anything of the assumption was tried, `poll` did not start. Everything as it was: [fault-docker-init.txt](results/fault-docker-init.txt), the run's log: [run-with-fault.log](results/run-with-fault.log).

```
error mounting "/usr/local/bin/docker-init" to rootfs at "/sbin/docker-init": create mountpoint for /sbin/docker-init mount: make mountpoint "/sbin/docker-init": openat docker-init: no such file or directory
```

| Tried, in this order | |
|---|---|
| waiting, 9 minutes | nothing changes: `poll`, `delegation`, `plugin-data` and `web-server` stay `Created`, three more are unhealthy |
| **the command again** | **exit 1, the same error.** `delegation` and `plugin-data` start, `poll` and with it the web server do not |
| `docker start` of it, three times | the same error each time |
| **`docker rm -f claude-sandbox-poll-1` and the command** | **exit 0, all 12 healthy** |

- **Observed:** the fault stays with that one container. Its writable layer is empty; the other containers of the same image, with the same layers below, started.
- **Not known:** the cause, and whether it comes on a real machine. Mounting the same layers by hand was refused (`permission denied`), so where in them it lies was not found.
- **What follows:** whoever sees it needs the second command. A message that only says "run it again" is wrong for it, the one in the lab's `install-host.sh` too. **For the user's decision:** a sentence in the README and in that message (0 to 2 lines), or `install-host.sh` removes what is `Created` and tries once more (about 4 lines). We would take the sentence, since nobody has seen it on a real machine.

## Verdict

Confirmed for this pair of commits.

## Limits

- A stand-in host ([../level2](../level2/README.md)), not a real machine; the lab's registry, not ghcr.io, and the lab's hand in place of CI's.
- The product's decided form is the lab's patch, not the product's code. The agent's image that a run builds is a small one that counts and answers.
- **One pair is one sample.** It shows that the rule let a right one through, not that it catches every wrong one. The holes that page 10 names, a field inside an argument, an answer, a chat event, stay.
- The chat of the web UI, a page left open in a browser and a run with plugins were not tried.

## What it needs in the product

Nothing for the assumption. For the fault: above.
