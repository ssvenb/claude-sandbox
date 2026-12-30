**Feasibility:** no assumptions

# Decided by the user

Decided on 2026-12-30, after the PoCs, and relayed to the researcher by the orchestrating agent. This page records them; requirements and architecture change only as `CLAUDE.md` says.

| # | Decided | Instead of |
|---|---|---|
| 1 | **Mounts from disk, nothing published.** `install-host.sh` still writes the compose file | publishing the file (level 2) |
| 1a | **A fixed version tag for each release, never moved; the images update with the compose file.** Made more exact by 1b to 1i, in which a bugfix comes without a new compose file | the one moving tag `main`, given up after [lab/050](../../lab/050-main-tag/README.md) (f) |
| 1b | **The compose file that `install-host.sh` writes from a release's archive names the version** | a variable or `.env` |
| 1c | **`install-host.sh` runs `docker compose up -d` itself at its end** | a command of its own after it (our recommendation until then) |
| 1d | **Versions are `<major>.<minor>.<bugfix>`**, [in the user's words](#the-versions) | the workflow's run number (our recommendation until then) |
| 1e | **CI sets them:** the major by hand, the minor for changes to interface directories, the bugfix otherwise | |
| 1f | **Two tags for each image:** `X.Y.Z`, fixed, and `X.Y`, moved to the newest bugfix. **The file names `X.Y`, without a digest**, with `pull_policy: always`. A host can be pinned by hand | "tag and digest", said before the scheme: [no bugfix could arrive](findings/09-version-on-host.md#digest) |
| 1g | **`docker compose up -d` is automatic enough** for a bugfix | fetching in the background |
| 1h | **What makes a minor: [the list](findings/10-interfaces.md#list), and the minor raised by hand** for what it cannot see. Every fix of the broker is a minor. No guard test, no check in the image | |
| 1i | **The first release is `0.1.0`** | `1.0.0`, our proposal |
| 2 | **The registry's price is accepted**: whoever can write to it gets the sandbox and its secrets at the next update, but not the host. Said for the tag `main`, and again for a bugfix by the tag `X.Y` (1f) | nothing for the registry's writer, as today |
| 3 | **The stack's systemd unit goes. No systemd unit of ours remains except the Docker broker's two** | |
| 4 | **Dropped:** the message naming who holds a taken port (STK-17), and the removal of foreign containers with our project's label (SEC-121) | keeping them, about 35 lines |
| 5 | **Late published address: neither the sysctl line nor the broker's loop. The web server's container starts last** | |
| 6 | **No trial on a real machine beforehand.** The [`docker-init` fault](#docker-init) stays open | our advice to try it first |
| 7 | **After the third PoC: the work is to be built** | |
| 8 | **One merged compose file**, `/etc/claude-sandbox/compose.yml`, with the options in it. [Not run in a PoC](findings/09-version-on-host.md#one-file) | the four files that [lab/066](../../lab/066-minor-update/README.md) used |
| 9 | **For the `docker-init` fault a sentence** in the README and in `install-host.sh`'s failure message. **No retry in code** | removing what is `Created` and trying once more, about 4 lines |
| 10 | **`install.sh`'s check of the compose template's version (STK-09) stays for a clone only** | for an archive too, where an older folder's `install.sh` [gives wrong advice](../../lab/067-no-older-image/README.md) |
| 11 | **STK-13, the removal of old images by `install.sh`, is dropped** | keeping it, 10 lines |

**The user's words on 1a:** "I changed my mind, introduce version tags, the images update with the compose file. Can we automate versions in CI/CD?" Offered a moving tag for each compose-file version, a fixed tag for each release, or both, the user chose "Fixed tag per release", knowing that an update is then two steps or one command with the version in it,
and that how the host learns the new version still has to be designed and tried.

<a id="the-versions"></a>
**The user's words on 1d:**

- "first part: only major refactors that change the architecture"
- "second part: a docker compose update is needed (new service, change of interfaces, etc.)"
- "third part: no structural changes, needs no docker compose update (can be installed just by restarting the docker stack, ideally the newest version is fetched automatically, for security updates, bugfixes, or small features, that don't touch the core)"

**On 1e:** "major: has to be set manually; minor: changes to interface directories (we might have to extract them for some components); bugfix: if none of the above apply".

**Taken as defaults**, to which the user did not object:

- People learn of a new version by GitHub's mails for releases: no code, and no line in the web UI.
- Old images stay until somebody runs `docker image prune`. The plain command leaves a minor's, which keep their names; [what removes them](findings/09-version-on-host.md#what-else-touches-the-images).

**Nothing else is decided.** How CI's program works the versions out, the one small extraction, `--pull missing` for `install.sh` and [the order of the migration](migration.md#order) are proposals, all of them run in the third PoC but for the extraction, for which an empty file stood.

<a id="carries-over"></a>
## What the PoCs show of the decided path, and what not

**A third PoC, 065 to 072, ran the decided path itself**, versions among it, before decisions 7 to 11: [its verdicts](options.md#assumptions). Two PoCs ran before decisions 1a to 1e: 040 to 049 with a published file and digests, 050 and 051 with the file on disk and the moving tag `main`. No version was run in either. What 050 and 051 show for them is in [09](findings/09-version-on-host.md#carries-over). What carries over from the first is **inference**:

| Experiment | Carries over | Does not |
|---|---|---|
| [040](../../lab/040-stack-from-compose/README.md), the real stack | mounts, users, rights, networks, the run | the image names. The broker has to take the runs' image from the `jobs` container here too ([050](../../lab/050-main-tag/README.md), (e)) |
| [041](../../lab/041-mounts-led-elsewhere/README.md), the home copies | all; the move stays the condition | |
| [042](../../lab/042-boot-without-unit/README.md), a boot | all: Docker starts the containers there are, and fetches nothing | |
| [043](../../lab/043-no-other-unit/README.md), units and migration | the listing, and all that is stopped, disabled, unmounted and deleted | root's files: the rendered one in place of the small one; and the order, now [lab/068's](migration.md#order) |
| [044](../../lab/044-update-keeps-session/README.md), an update beside a session | that the run goes on | that only what has another image is made anew: so for a bugfix, **not for a minor**, whose tag is another for every image ([F2](experiments/fixed-tags.md#f2), [lab/066](../../lab/066-minor-update/README.md)) |
| [045](../../lab/045-publish-and-fetch/README.md), publishing | that the rendering stays on the host | the rest, the guard too |
| [046](../../lab/046-late-address/README.md), a late address | what fails, at a boot and at an update | both remedies, by decision 5. In their place: [051](../../lab/051-web-server-last/README.md) |
| [047](../../lab/047-docker-restart-sysbox/README.md), Docker's restart | coming back without a snapshot, and the check for other running containers | |
| [048](../../lab/048-network-gone/README.md), a network that is gone | all | |
| [049](../../lab/049-wait-one-shot/README.md), Compose's version | no one-shot container, so nothing to settle | 5.7.1 as the least rested on the published file. The least for this path is not determined; only 5.8.1 was run |

<a id="docker-init"></a>
## A fault that nobody has explained

**Fact** ([lab/050](../../lab/050-main-tag/README.md)): two times, perhaps three, one container did not start, since runc could not mount `docker-init`; the command ended with 1. The third time the message was not kept. In 88 exchanges made to bring it about it did not come. It came once more in [lab/070](../../lab/070-bugfix-on-older-host/README.md#docker-init), at a first start.

- **The cause is unknown, and stays open.** It needs no moved tag. Whether the nested sandbox makes it is not known.
- **Running the command again does not help**, nor does waiting or `docker start` (lab/070). **What helped, the one time it was tried:** `docker rm -f` of the container that does not start, then the command.
- **Decided (9):** the README and `install-host.sh`'s failure message say that; no code tries again. A message that only says "run it again" is wrong for it.
- It matters more now, since a minor makes all containers anew. A run on a real machine would settle it; **the user goes on without one**, so it stays open.

## What the decided path asks for besides

- **`install.sh` hands on no images any more.** With today's code it brought the archive's older images back (lab/050, (e)). Three one-line changes there and two lines in the broker repair it, also with the stack's unit deleted; for versions shown by [lab/067](../../lab/067-no-older-image/README.md).
- **A minor's old images keep their names**, and stay until somebody removes them. [One command does](findings/09-version-on-host.md#what-else-touches-the-images).
- **`install-host.sh` rewrites the options that `install.sh` had set before it brings the stack up** ([why](findings/09-version-on-host.md#one-file)).
- **The balance:** about −130 to −145 lines against today ([counted](findings/09-version-on-host.md#balance)), not −215 as we had estimated.
