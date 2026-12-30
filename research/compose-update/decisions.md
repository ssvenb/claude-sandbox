**Feasibility:** no assumptions

# Decided by the user

Decided on 2026-12-30, after the PoCs, and relayed to the researcher by the orchestrating agent. This page records them; requirements and architecture change only as `CLAUDE.md` says.

| # | Decided | Instead of |
|---|---|---|
| 1 | **Mounts from disk, nothing published.** `install-host.sh` still writes the compose file | publishing the file (level 2) |
| 1a | **A fixed version tag for each release, never moved; the images update with the compose file** | the one moving tag `main`, given up after [lab/050](../../lab/050-main-tag/README.md) (f) |
| 2 | **The registry's price is accepted**: whoever can write to it gets the sandbox and its secrets at the next update, but not the host. Said when the images were to come by a moving tag | nothing for the registry's writer, as today |
| 3 | **The stack's systemd unit goes. No systemd unit of ours remains except the Docker broker's two** | |
| 4 | **Dropped:** the message naming who holds a taken port (STK-17), and the removal of foreign containers with our project's label (SEC-121) | keeping them, about 35 lines |
| 5 | **Late published address: neither the sysctl line nor the broker's loop. The web server's container starts last** | |

**The user's words on 1a:** "I changed my mind, introduce version tags, the images update with the compose file. Can we automate versions in CI/CD?" Offered a moving tag for each compose-file version, a fixed tag for each release, or both, the user chose "Fixed tag per release", knowing that an update is then two steps or one command with the version in it,
and that how the host learns the new version still has to be designed and tried.

**Still open**, each with our recommendation:

- **How CI numbers the releases**: [compared](findings/08-release-numbers.md).
- **Where the version lives on the host, and the commands of an update**: [compared](findings/09-version-on-host.md).
- **Whether the file names each image's digest too**: [why](findings/09-version-on-host.md#digest).
- **How somebody learns of a new version**: [ways](findings/09-version-on-host.md#learning).

<a id="carries-over"></a>
## What the PoCs show of the decided path, and what not

Two PoCs ran before decision 1a: 040 to 049 with a published file and digests, 050 and 051 with the file on disk and the moving tag `main`. **Fixed tags were run in neither.** What 050 and 051 show for them is in [09](findings/09-version-on-host.md#carries-over). What carries over from the first is **inference**:

| Experiment | Carries over | Does not |
|---|---|---|
| [040](../../lab/040-stack-from-compose/README.md), the real stack | mounts, users, rights, networks, the run | the image names. The broker has to take the runs' image from the `jobs` container here too ([050](../../lab/050-main-tag/README.md), (e)) |
| [041](../../lab/041-mounts-led-elsewhere/README.md), the home copies | all; the move stays the condition | |
| [042](../../lab/042-boot-without-unit/README.md), a boot | all: Docker starts the containers there are, and fetches nothing | |
| [043](../../lab/043-no-other-unit/README.md), units and migration | the listing, and all that is stopped, disabled, unmounted and deleted | root's files: the rendered one in place of the small one |
| [044](../../lab/044-update-keeps-session/README.md), an update beside a session | that the run goes on | **that only what has another image is made anew**: with a tag for each release every container is ([F2](experiments/fixed-tags.md#f2)) |
| [045](../../lab/045-publish-and-fetch/README.md), publishing | that the rendering stays on the host | the rest, the guard too |
| [046](../../lab/046-late-address/README.md), a late address | what fails, at a boot and at an update | both remedies, by decision 5. In their place: [051](../../lab/051-web-server-last/README.md) |
| [047](../../lab/047-docker-restart-sysbox/README.md), Docker's restart | coming back without a snapshot, and the check for other running containers | |
| [048](../../lab/048-network-gone/README.md), a network that is gone | all | |
| [049](../../lab/049-wait-one-shot/README.md), Compose's version | no one-shot container, so nothing to settle | 5.7.1 as the least rested on the published file. The least for this path is not determined; only 5.8.1 was run |

<a id="docker-init"></a>
## A fault that nobody has explained

**Fact** ([lab/050](../../lab/050-main-tag/README.md)): two times, perhaps three, one container did not start, since runc could not mount `docker-init`; the command ended with 1. The third time the message was not kept. In 88 exchanges made to bring it about it did not come.

- **Cause unknown.** It came at a first start too, so it needs no moved tag. Whether the nested sandbox makes it is not known.
- **Untested whether running the command again helps.**
- It matters more now, since a fixed tag makes all containers anew at each update. **A run on a real machine would settle it.**

## What the decided path asks for besides

- **`install.sh` hands on no images any more.** With today's code it brought the archive's older images back (lab/050, (e)). Three one-line changes there and two lines in the broker repair it, also with the stack's unit deleted.
- **Old images keep their names**, and stay until somebody removes them. [One command does](findings/09-version-on-host.md#what-else-touches-the-images).
- **The balance:** about −240 lines in the form we recommend ([counted](findings/09-version-on-host.md#balance)), against about −200 for the tag `main`.
