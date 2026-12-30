**Feasibility:** doable

# Options and recommendation

**Decided** ([decisions](decisions.md)): mounts from disk, no published file, **a fixed tag for each release, the images updating with the compose file**. What is open of it is compared in [08](findings/08-release-numbers.md) and [09](findings/09-version-on-host.md), and recommended [below](#recommendation).

The table compares the levels as they stood before that. The decided path is none of its columns: nearest is "Today", without the unit, with the images from the file.

The command is the same at every level: `sudo docker compose -f /etc/claude-sandbox/compose.yml up -d` (level 1 adds `--pull always`).
At every level it needs the stack's mounts on disk first ([findings/01](findings/01-stack-py.md)); that is also what lets the unit go.
**That first step can stand alone**, with nothing published.

| | Today | 1. Images | 2. Images and file | 3. Broker too |
|---|---|---|---|---|
| **An update is** | archive, `install.sh`, at times `install-host.sh` | one command | one command | one command |
| **Still needs `install-host.sh`** | a change of the file or the broker | the same | a change of the broker, or a new thing on the host | Docker, Sysbox |
| **Says so when that is due** | yes (STK-09) | no. A tag for each template version would only keep images that do not fit away, silently | **yes**, before anything is touched ([E8](experiments/compose.md#e8)) | yes |
| **Images fit together** | digests | four tags that move one by one | **digests, as one set** | the same |
| **Our units left** | stack, broker's two | broker's two | broker's two | none |
| **Who decides what runs in the containers** | the release's list of digests; **the registry alone changes nothing** | **who writes the registry**, at every update | who writes the registry, at every update | the same as 2 |
| **Who can become root by a release** | who writes the GitHub release, when root runs its install-host.sh | the same as today | **who writes the registry too**, at every update | the same as 2 |
| **Requirement IDs whose text changes** ([list](affected-ids.md)) | — | about 30 | about 45 | about 60 |
| **Work** | — | medium | medium to large: the file is published by CI, and still rendered on the host for a clone ([balance](#balance)) | large: 2, and [four more pieces](findings/04-broker-container.md#the-work) |
| **OpenShell later** | — | a little harder | **easier** | neither |

How often each part changes says little yet: since the stack reached `main` on 2026-12-29 one commit changed the broker and none the compose template. During its making the template's version went from 1 to 11 within four days.

<a id="balance"></a>
## The balance: is it simpler?

The user's aim is that this change makes the project simpler, and that no systemd unit of ours remains except the Docker broker's. **Both ways below meet the second**, on a new and on a migrated machine ([lab/043](../../lab/043-no-other-unit/README.md)). In lines, by the PoC's count of today's code and its estimate of what comes
([lab/level2](../../lab/level2/README.md#net-balance-of-level-2-as-tested)):

| | Host | CI and tests | **Together** | Ways to get the file |
|---|---|---|---|---|
| **Mounts from disk, nothing published**: install-host.sh writes the file as today, for an archive and a clone alike | about −200 | about +50 | **about −150** | one |
| **Level 2**: the file published | about −210 | about +130 | **about −80** | two: the registry's, and a clone's from disk |

- **All of the gain comes from mounting from disk.** The staging (95 lines) and the unit (25) go with it. Publishing costs more lines than it saves.
- **What stays on the host either way:** the rendering and the manifests' checks (155), which an install from a clone needs; the options; and **the check that no other container runs before Docker is restarted** (about 45, with what finds the stack's containers).
- **The decided path starts from the first row.** With a fixed tag for each release it comes to **about −240** in the form we recommend; the tag `main` had about −200 ([both counted](findings/09-version-on-host.md#balance)).
- **Both numbers assume** the sysctl for the late address (about 3 lines, decided against), no snapshot around Docker's restart, and that the port check and the removal of strangers go. Each of these that is kept makes the gain smaller. Keeping the last two is about 35 lines of today's code (our count).
- Once, and then deleted: the migration script, about 100.
- **Untested:** level 2 from a clone, and the first row as a whole. The PoC ran its mounts, boot and restart, with a published file.

<a id="who-becomes-root"></a>
## The price: what the registry's writer gets

**Decided: the price of level 1 is accepted**, when the images were to come by a moving tag. A fixed tag has the same price at an update, and a digest behind it takes it away for about 15 lines ([09](findings/09-version-on-host.md#digest)). Level 2 was not chosen because the PoC showed that publishing the file [adds more logic than it removes](#balance); the user gave no word on its price. One command that fetches the newest takes what the registry says at that moment. **Both level 1 and level 2 cost security against today**; level 2 costs more.

| | Whoever writes our registry, and nothing else, gets |
|---|---|
| **Today** | **nothing.** install.sh hands over the digests of the archive's `images.json`, and root's program fetches those alone (STK-05, `fetched` in `src/broker/stack.py`). It takes the GitHub release too, and somebody who installs from it |
| **Level 1** | at the next update, **the sandbox**: code of their own in its containers, and with it the service key, the authentications with their secrets, the signing key, the agents' logins. Not the host: root's file still confines the containers |
| **Level 2** | that, **and the host as root**: Compose applies a file as written ([trust]), and a file can ask for `privileged` and the host's disk |

- **Who that is:** CI on the default branch (CI-38) and the repository's owner. Today a harmful archive needs the permission to write releases (CI-51) and a person who unpacks it and runs its installers.
- **What keeps today's safety:** digests. At level 1 each image's digest in `.env`, at level 2 the one digest of the file in place of `:main`. Then somebody has to bring the new digest from elsewhere first, and an update is **two steps**.
  One command that finds the newest by itself and this safety do not go together.
- **Mounts from disk with nothing published** changes nothing here: the digests come with the archive, as today.

<a id="recommendation"></a>
## Recommendation, without OpenShell

**The compose file names the release's tag, `install-host.sh` writes it, CI counts the releases by its own run number.** Fixed tags are decided; this form of them is ours to propose and the user's to decide.

An update is then:

```bash
curl -fL https://github.com/ssvenb/claude-sandbox/releases/latest/download/claude-sandbox.tar.gz | tar -xz
sudo ./claude-sandbox-v2774/install-host.sh --user "$USER"
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
```

| | The tag `main` (withdrawn) | **The file names the tag (recommended)** | `${VERSION}` in `.env` |
|---|---|---|---|
| An update | one command, at times `install-host.sh` before it | archive, `install-host.sh`, one command | one command with the version in it, at times `install-host.sh` before it |
| **Images that do not fit the file** | can arrive, and the command looks like a success | **cannot arrive**, if CI [compares the inputs](findings/08-release-numbers.md#weekly) | can arrive, the same |
| To know beforehand | whether the file has changed | nothing | the version, and whether the file has changed |
| Containers made anew | those whose image changed | **all 12** | all 12 |
| Who writes the registry gets, at an update | the sandbox and its secrets | the same; nothing with digests, about 15 lines | the sandbox and its secrets |
| Going back to a release | no | yes (untested) | the images alone |
| Lines, about | −200 | **−240** | −215, with a check |
| Our units | the broker's two | the broker's two | the broker's two |

**In steps:**

1. **The home copies move** [to a place of their own](findings/01-stack-py.md#homes), **first**: without that, subpath mounts are not safe ([lab/041](../../lab/041-mounts-led-elsewhere/README.md)).
2. **Mounts from disk.** Files where they lie, the volume by subpath, the host's values in `.env`. `claude-sandbox-stack.service` goes, by [the migration](migration.md). The web server's container starts last.
3. **CI makes a release each time** ([08](findings/08-release-numbers.md)), and the file and `install.sh` go by its tag ([09](findings/09-version-on-host.md)).
4. **Beside it:** [one base for the three images](findings/05-image-per-service.md#a-cheaper-gain-one-base). No image for each service.

A small PoC of the update (ASM-94, ASM-95) fits before step 3.

```mermaid
flowchart LR
  ci["CI: release v2774"] --> reg[("ghcr.io: four images, tag v2774")]
  ci --> arc["GitHub release v2774: the archive"]
  arc --> inst["sudo install-host.sh"]
  inst -- "writes the tag v2774" --> etc["/etc/claude-sandbox: compose file, .env"]
  inst --> brk["broker: two systemd units, as today"]
  cmd["sudo docker compose up -d"] --> etc
  etc -- "tag" --> reg
  reg --> stack["the stack; Docker restarts it at a boot"]
  var["/var/lib/claude-sandbox: keys, files"] -- mounted --> stack
  brk --> stack
```

**Trade-offs, said plainly**

- **An update is no longer one command**, and needs `install-host.sh` each time, also where only an image has changed. In return no image can come that does not fit, provided that CI releases none of older inputs ([one comparison](findings/08-release-numbers.md#weekly)).
- **Every update restarts the whole stack.** Open runs go on, by what lab/050 showed for each image; all at once is untested (ASM-94).
- The registry's writer gets the sandbox and its secrets at an update, unless the file names the digests too.
- At each update without the web UI's address there (a VPN that is down) the web UI is down until the command is run again ([lab/051](../../lab/051-web-server-last/README.md)).
- A taken port is reported by Docker's own message, and a stranger's container with our label is left where it is. Accepted.
- Whoever stops a container by hand finds it stopped after a boot.
- Where install-host.sh is cut short between removing the containers and bringing them back, a boot no longer repairs it; the command does ([lab/047](../../lab/047-docker-restart-sysbox/README.md)).
- run.sh stays the version of the unpacked archive, and says so where an operation no longer fits (SVC-49). Old images stay until somebody removes them ([one command](findings/09-version-on-host.md#what-else-touches-the-images)).

## Recommendation, with OpenShell in mind

**The same.** The mounts from disk carry over whole. Level 2 is how OpenShell itself is deployed, so a decision for that move would be a reason to look at publishing again. It adds two **don'ts**: do not put the broker into a container now, and do not split images by service; both are decided
anew, or thrown away, by such a move. [Why](findings/06-openshell.md).

<a id="questions"></a>
## Questions only the user can answer

| # | Question | Our recommendation |
|---|---|---|
| 1 | **Does the compose file name the version, so that an update is the archive, `install-host.sh` and the command?** Or is one command with the version in it worth a check, and a failure that looks like a success where the check is missing? | the file names it |
| 2 | **Should the file name each image's digest behind the tag?** About 15 lines. ghcr.io cannot lock a tag, and whoever may write there could otherwise change a release before a host fetches it. You accepted that for a moving tag; here the reason for it is gone | yes; the least logic is without |
| 3 | **Is a plain counter as version enough**, `v2773` with gaps, or do you want the date in it, `20261230.2773`, for two lines more? | the counter |
| 4 | **Should `install-host.sh` run the last command itself?** About 3 lines; an update is then two steps | leave it out at first |
| 5 | **How should somebody learn of a new version?** [Ways](findings/09-version-on-host.md#learning) | GitHub's own mail for releases, no code |
| 6 | **May old images stay until somebody removes them by one command?** | yes |
| 7 | **Can somebody try it once on a real machine?** That alone settles [the unexplained fault](decisions.md#docker-init) | yes, before the migration |

For the owner to do, once: switch on "Enable release immutability" in the repository's settings when CI makes a release each time.

<a id="which-tag"></a>
### Which moving tag

**No longer asked.** `main` or one for each template version was open until 2026-12-30, when the user chose a fixed tag for each release, after seeing what lab/050 (f) showed of `main` with an older file.

<a id="assumptions"></a>
## Assumptions and the PoCs' verdicts

What carries over to the decided path: [from the first PoC](decisions.md#carries-over), [from the second](findings/09-version-on-host.md#carries-over). Five are new and `untested`.

Run on 2026-12-30 with the real images on stand-in hosts ([lab/level2](../../lab/level2/README.md)), merged with pull requests #583 (040 to 049) and #589 (050, 051).

| ID | In short | Status | On |
|---|---|---|---|
| ASM-54 | the real stack runs without `stack.py up` | `doable` ([lab/040](../../lab/040-stack-from-compose/README.md)) | [02](findings/02-mechanisms.md) |
| ASM-65 | no container can lead another's mount elsewhere, **only once the home copies have moved** | `doable` ([lab/041](../../lab/041-mounts-led-elsewhere/README.md)) | [01](findings/01-stack-py.md) |
| ASM-55 | it comes up after a real boot | `doable` ([lab/042](../../lab/042-boot-without-unit/README.md)) | [03](findings/03-boot-and-restart.md) |
| ASM-58 | an update leaves a running session alone, and changes only what differs | `doable` ([lab/044](../../lab/044-update-keeps-session/README.md)): for each of the four images only its containers were made anew, the run's output had every line once | this page |
| ASM-57 | CI publishes the file, root fetches it without a login | `inconclusive` ([lab/045](../../lab/045-publish-and-fetch/README.md)): untested for CI and ghcr.io, the rest holds against a registry of its own | [02](findings/02-mechanisms.md) |
| ASM-56 | the late address | `doable` ([lab/046](../../lab/046-late-address/README.md)), after a boot; not an update without the address | [03](findings/03-boot-and-restart.md) |
| ASM-59 | Docker's restart, Sysbox's installation | `doable` ([lab/047](../../lab/047-docker-restart-sysbox/README.md)) | [03](findings/03-boot-and-restart.md) |
| ASM-60 | a network that is gone | `doable` ([lab/048](../../lab/048-network-gone/README.md)) | [02](findings/02-mechanisms.md) |
| ASM-81 | the one command with the moving tag `main` | `doable` ([lab/050](../../lab/050-main-tag/README.md)): (a) to (d); (e) with small changes; (f) a file that is too old is not said clearly. **The tag is withdrawn since** | [02](findings/02-mechanisms.md) |
| ASM-80 | the published container started last | `doable` ([lab/051](../../lab/051-web-server-last/README.md)) | [07](findings/07-late-address.md) |
| **ASM-94** | an update by a fixed tag, an open run beside it | `untested` | [09](findings/09-version-on-host.md) |
| **ASM-95** | `install.sh` and a new run bring no older image back | `untested` | [09](findings/09-version-on-host.md) |
| **ASM-96** | CI makes a release with its number at GitHub | `untested` | [08](findings/08-release-numbers.md) |
| **ASM-97** | a clone's file and update | `untested` | [09](findings/09-version-on-host.md) |
| **ASM-98** | the weekly build releases no image of older inputs | `untested` | [08](findings/08-release-numbers.md) |
| ASM-63 | one base for the images | `untested` | [05](findings/05-image-per-service.md) |
| ASM-61, ASM-62 | only for level 3 | `untested` | [04](findings/04-broker-container.md) |
| ASM-64 | only for a move to OpenShell | `untested` | [06](findings/06-openshell.md) |

Without an ID: no unit of ours but the broker's two, **confirmed** ([lab/043](../../lab/043-no-other-unit/README.md)); that `up --wait` needs Compose 5.8.1, **refuted**, 5.7.1 is enough ([lab/049](../../lab/049-wait-one-shot/README.md)).

**Still untested:** fixed tags on the real stack; an older broker with newer images (cannot come up in the recommended form); an installation from a clone, whose images are built on the machine (STK-39); a migration while a run is open; publishing to ghcr.io from CI (not needed any more); a physical machine.

**Confidence:** high that the mounts from disk work and that the unit can go; medium for the numbers of lines, whose larger part is counted and the rest estimated.
