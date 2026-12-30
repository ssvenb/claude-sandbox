**Feasibility:** no assumptions

# Decided by the user

Decided on 2026-12-30, after the PoC, and relayed to the researcher by the orchestrating agent. This page records them; requirements and architecture change only as `CLAUDE.md` says.

| # | Decided | Instead of |
|---|---|---|
| 1 | **Update path: mounts from disk, moving image tags, nothing published.** `install-host.sh` still writes the compose file. A release that changes that file still needs `install-host.sh` | digests from the archive (our recommendation until then), and publishing the file (level 2) |
| 2 | **The registry's price is accepted**: whoever can write to it gets the sandbox and its secrets at the next update, but not the host | nothing for the registry's writer, as today |
| 3 | **The stack's systemd unit goes.** Only the Docker broker's two remain | |
| 4 | **Dropped:** the message naming who holds a taken port (STK-17), and the removal of foreign containers with our project's label (SEC-121) | keeping them, about 35 lines |
| 5 | **Late published address: neither the sysctl line nor the broker's loop** | |

The one command:

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d --pull always
```

**Still open:**

- **Which moving tag**: `main`, which CI moves today, or one for each template version, our proposal. [Compared](options.md#which-tag).
- **A late address**: what happens with it instead. The user asked about a retry loop in the web server's image: [assessed here](findings/07-late-address.md), with a recommendation, not decided.

<a id="carries-over"></a>
## What the PoC shows of the decided path, and what not

**Tags in place of digests were researched as [level 1](options.md) and not run in the PoC.** Every experiment there had a published file with digests. What carries over is **inference**:

| Experiment | Carries over | Does not |
|---|---|---|
| [040](../../lab/040-stack-from-compose/README.md), the real stack | mounts, users, rights, networks, the run | the image names: a tag that is fetched at each update. The broker has to take the runs' image from the `jobs` container here too |
| [041](../../lab/041-mounts-led-elsewhere/README.md), the home copies | all; the move stays the condition | |
| [042](../../lab/042-boot-without-unit/README.md), a boot | all: Docker starts the containers there are, and fetches nothing | |
| [043](../../lab/043-no-other-unit/README.md), units and migration | the listing, and all that is stopped, disabled, unmounted and deleted | root's files: the rendered one in place of the small one |
| [044](../../lab/044-update-keeps-session/README.md), an update beside a session | that Compose makes anew only what has another image, and that the run goes on | that a **moved tag** has the same effect with `--pull always` (ASM-81) |
| [045](../../lab/045-publish-and-fetch/README.md), publishing | that the rendering stays on the host | **the rest, the guard too**: no new file arrives that could refuse. Our proposal in its place, a tag for each template version, is [open](options.md#which-tag) |
| [046](../../lab/046-late-address/README.md), a late address | what fails, at a boot and at an update | both remedies, by decision 5 |
| [047](../../lab/047-docker-restart-sysbox/README.md), Docker's restart | coming back without a snapshot, and the check for other running containers | |
| [048](../../lab/048-network-gone/README.md), a network that is gone | all | |
| [049](../../lab/049-wait-one-shot/README.md), Compose's version | no one-shot container, so nothing to settle | 5.7.1 as the least rested on the published file. The least for this path is not determined; only 5.8.1 was run |

## What the decided path asks for besides

**Inference**, from the code at `3fe72bbc`:

- **A choice of the tag**, which is [open](options.md#which-tag). With `main` a host with an older compose file can get images that do not fit it; with a tag for each template version, our proposal, it gets nothing new.
- **Word that `install-host.sh` is due**, which neither tag gives: General in the web UI for instance (WEB-335). Open too.
- **Four tags move one by one** (CI-46), so an update in between can fetch a set that was never tested together. The next update repairs it. Digests did not have this gap.
- **`install.sh` has to go by the same tags.** If it still handed over the archive's digests, a changed option would put the stack back to the old archive's images.
- **A clone** has its images from its own machine (STK-39). Its update stays `git pull` and `./install.sh`, since `--pull always` asks the registry for each image.
- **Old images** stay after the command, since `install.sh` removes them today (STK-13). `docker image prune` does it by hand.
- **The balance** of about −150 lines was counted for digests. This path was not counted; its CI part, the tag by version, comes on top, and the handling of digests goes.
