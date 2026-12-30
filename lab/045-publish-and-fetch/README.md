---
tests: [ASM-57]
verdict: inconclusive
---

# 045: CI publishes the compose file, root fetches it without a registry login

## Assumption

> A CI job with `GITHUB_TOKEN` and `packages: write` alone publishes the stack's compose file, bind mounts in it, to ghcr.io with `docker compose publish -y`, and root on another machine, without a login to the registry and without a terminal, brings it up through a local file's `include`. Refuted if ghcr.io refuses the artifact, or a login or an answer is asked for.

Source: [ASM-57](../../research/assumptions.md), page
[research/compose-update/findings/02-mechanisms.md](../../research/compose-update/findings/02-mechanisms.md).

## Hypothesis

`docker compose publish -y` takes the stack's real file, bind mounts in it, with a login that only the publisher has; root, who has none, brings it up by `include`, with no terminal and no question.

## Criteria

- Confirmed: a workflow's job with `GITHUB_TOKEN` and `packages: write` publishes to ghcr.io, and root on another machine brings it up without a login.
- Refuted: ghcr.io refuses the artifact, or a login or an answer is asked for. What cannot be run here stays `untested`.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 1 minute). Raw output: [results/run.log](results/run.log).

## Results

- **Observed:** `docker compose publish -y` of 5.8.1 takes the stack's real file with its bind mounts, without a terminal: one layer of 15 kB. Its required variables must have some value where it is published. Without the login the registry refuses.
- **Observed:** root, with no Docker login at all and no terminal, brought the stack up through `include`: exit 0 after 28 s, nothing asked.
- **Observed:** from ghcr.io itself, Compose without a login read the manifest of our public `claude-sandbox-services`, and said only that it is no compose file.
- **Observed:** the guard. A release that requires `CLAUDE_SANDBOX_HOST_PART_2` stops the command with "this release needs a newer host part: run install-host.sh of its archive", and no container is touched.
- **UNTESTED:** that a workflow's `GITHUB_TOKEN` with `packages: write` publishes such an artifact to ghcr.io, and that root then fetches that very one.

## Verdict

**Untested** for the part that CI and ghcr.io play; what could be run here holds. Front matter: `inconclusive`, the lab's word for it.

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

**What the untested part would need:** a workflow on a branch with `permissions: packages: write` that runs the publishing step once. This run may push only `lab/`, and its token has no right to packages. A new package at ghcr.io starts out private: the owner has to make `claude-sandbox-stack` public once, by hand.

| | What | Lines |
|---|---|---|
| Moves | `render` and the manifests' checks, from `stack.py` to CI | 155 |
| Comes | the file made the same for every host, images by digest ([release.py](../level2/release.py), `published_file`); fewer where the template is written so from the start | about 40 |
| Comes | a CI job after `images`, that publishes, waits for all four images and checks the result | about 40 |
| Comes | the guard: a line in the release, a line in `.env` | 2 |
| Goes | the rendered `/etc/claude-sandbox/compose.yml`, the template's version and its check (STK-09) | about 20 |

**For the user's decision:** this step adds more logic than it removes. What it buys is that a changed compose file arrives by the same one command. Without it (the unit and the staging gone, the file still written by `install-host.sh`) most of the simplification is there already,
and whoever can write to the registry does not become root on the host.
