---
tests: [ASM-100]
verdict: confirmed
---

# 065: a bugfix update: `docker compose up -d` under the moved tag `X.Y`

## Assumption

> On a stand-in host with the real stack, whose compose file names the four images by `1.4` with `pull_policy: always` (the sign-in's `missing`), and with a run open: after CI has moved one image's `1.4`, a plain `sudo docker compose -f /etc/claude-sandbox/compose.yml up -d` makes that image's containers alone anew and the run goes on; again it makes none anew; `systemctl restart docker` and a boot fetch nothing; without the registry it ends with an error and touches no container. Refuted if another container has a new ID, the run ends, or a newer image does not arrive.

Source: [ASM-100](../../research/assumptions.md), page
[research/compose-update/findings/09-version-on-host.md](../../research/compose-update/findings/09-version-on-host.md).

## Hypothesis

`pull_policy: always` has the plain command look at the moved tag, and Compose compares images by ID, so what lab/075 showed of `main` with `--pull always` holds. Docker's restart and a boot go by the containers there are.

## Criteria

- Confirmed: for each of the four images only its containers have new IDs; the run's containers keep ID and start, its output has every line once, a prompt is answered with those before it; the command again makes none anew; after Docker's restart and a boot the same containers of the same images are there and the registry had no request; without the registry the command fails and touches nothing; the listing of units has the broker's two alone after each step.
- Refuted: the opposite of any, or another unit is needed.

## Timebox

1 hour.

<!-- results -->
## How to run

`./run.sh` (about 3 minutes). Raw output: [results/run.log](results/run.log). Versions and the host: [../level2](../level2/README.md). The product in the decided form, made in a copy: [decided.py](../level2/decided.py); releases and hosts: [versions.py](../level2/versions.py).

## Results

The command each time, with no more words: `sudo docker compose -f /etc/claude-sandbox/compose.yml up -d`. The open run is `run.sh` on a terminal that stays open.

| | Made anew | The command took | The open run |
|---|---|---|---|
| nothing new | none | 0.5 s | goes on |
| `0.1.1`, `services` | its seven | 8.0 s | goes on |
| `0.1.2`, `drivers` | `sweep`, `orchestrator`, `web` | 3.6 s | goes on |
| `0.1.3`, `runs` | `jobs` | 2.0 s | goes on |
| `0.1.4`, `web-server` | `web-server` | 2.0 s | goes on |
| the command once more | none | 0.6 s | goes on |

- **The run:** its three containers keep ID and start, the terminal has every line once and stays open, each prompt is answered.
- **The web UI's pages** are away only where its own image is another, for 1.2 s. Its API gives no answer for about 2 s where `services` or `drivers` is.
- **The registry away:** exit 1, `connection refused` with the registry's name, nothing touched. `--pull missing` behind the command does without a registry.
- **`systemctl restart docker` and a boot**, `0.1.5` being out: the same 12 containers of the same images, not one request to the registry. The run's own containers end with Docker, as today. The next command brings `0.1.5`.
- **Units** after each step: the broker's two alone.

## Verdict

Confirmed, point 1 of the task with it.

## Limits

- A stand-in host ([../level2](../level2/README.md)), not a real machine; the lab's registry, not ghcr.io, and the lab's hand in place of CI's.
- The product's decided form is the lab's patch, not the product's code. The agent's image that a run builds is a small one that counts and answers.

## What it needs in the product

`pull_policy: always` in place of `never` (0 lines more), and the names with registry and `X.Y` (about 3 lines in `render`). The rest is what mounting from disk needs: [the balance](../level2/README.md#balance-of-the-decided-form).
