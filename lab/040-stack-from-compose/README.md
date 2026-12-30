---
tests: [ASM-54]
verdict: confirmed
---

# 040: the real stack runs from a published file, without `stack.py up`

## Assumption

> The stack's real images run from a compose file that names root's files where they lie in `/var/lib/claude-sandbox/<uid>` and the directories of the stack's volume by `subpath` (the home copies at `state/homes`, ASM-65), with uid, gid and address blocks from a `.env`: after one `docker compose up -d --wait`, without `stack.py up`, every container is healthy, and a run starts and answers a prompt or a stand-in's. Refuted if a container needs another mount, capability or program of the host's.

Source: [ASM-54](../../research/assumptions.md), page
[research/compose-update/findings/02-mechanisms.md](../../research/compose-update/findings/02-mechanisms.md).

## Hypothesis

After the host part has run once, the one command brings up all of the real stack's containers from the published file. `docker inspect` shows for each the user, capabilities, security options, networks and tmpfs of today's stack, and only the mounts' sources differ. A run then starts and answers. The alternative, expected to lose: today's rendered file started by plain Compose, without `stack.py`.

## Criteria

- Confirmed: `up -d --wait` ends with 0, every container is healthy, a run answers a prompt, and no container has a mount target, capability or namespace that today's has not. Also with the Google sign-in instead of the published port.
- Refuted: a container needs another mount, capability or program of the host's, or stays unhealthy.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 2 minutes). Raw output: [results/run.log](results/run.log). Versions: [../level2](../level2/README.md).

## Results

- One command, on a machine that had root's files and no image or container: exit 0 after 24.5 s, all 12 containers `running healthy`.
- The only source under `/run` is `/run/claude-sandbox`, the broker's socket directory. Everything else is a file of `/var/lib/claude-sandbox/1234` or a directory of the volume.
- Against today's stack, brought up by the unchanged `install-host.sh` and `install.sh` on a second host: the same 12 containers, with the same user, capabilities, security options, namespaces, tmpfs, sysctls, networks and ports.
  Two differences: the agent service has the home copies as a mount of their own (ASM-65), and `web` lacks `--installed-with` and `--from-archive`, which this lab's host part does not write.
- A run built its agent's image, started and answered twice, the second time knowing the first.
- With the Google sign-in: 13 containers, the sign-in answers `/ping`. Nobody signed in at Google.
- The alternative, today's file by plain Compose: `bind source path does not exist: /run/claude-sandbox-stack/passwd`.
- Of the broker's own operations, `stack.token`, `stack.status` and `stack.export` ran unchanged against root's small file; `stack.up` and `stack.restart` ask for options that this host part does not keep. Whether `stack.status` says all it should was not looked at.

## Verdict

Confirmed. No container needs another mount, capability or program of the host's.

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine. **Untested: level 2 from a clone**, whose images are built on the machine and have no registry's digest (STK-39). Every host here had the published file and the registry's images. The networks, the images and the installers are the real ones.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

| | What | Lines |
|---|---|---|
| Goes | staging in `stack.py`: `mount`, `put`, `drop`, `alone`, `variable`, `digest`, `tree`, `kept_path` | 95 |
| Goes | `up`, `start`, `restart`, `fetched`, `has_image`, `without_image` shrink to calls of Compose | 68 to about 20 |
| Stays | `render` and the manifests' checks: an install from a clone needs them on the host ([045](../045-publish-and-fetch/README.md)) | 155 |
| Comes | whoever changes an option writes `.env` and `host.yml`, in place of `with_options` (34) | about 50 |
| Comes | the volume's directories made once, by the host part | about 15 |
| Comes | the broker takes the runs' image from the `jobs` container, as no image has its bare name any more ([patch_product.py](../level2/patch_product.py)) | 2 |

**No preparing container is needed**: the host part makes what is missing.
**One thing to solve:** `host.yml` holds the web driver's whole command, since a list cannot be added to. A release that changes that command would be overridden by the old one. Taking its options from the environment instead is about 10 lines in `drivers/web`.
