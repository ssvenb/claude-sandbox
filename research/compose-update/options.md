**Feasibility:** doable

# Options and recommendation

**Decided** ([decisions](decisions.md)): mounts from disk, images by moving tags, no published file; in the table below, column 1.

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
- **The decided path is the first row with tags in place of digests, and was not counted.** It drops the handling of digests; a tag for each template version, if [picked](#which-tag), adds to CI.
- **Both numbers assume** the sysctl for the late address (about 3 lines, decided against), no snapshot around Docker's restart, and that the port check and the removal of strangers go. Each of these that is kept makes the gain smaller. Keeping the last two is about 35 lines of today's code (our count).
- Once, and then deleted: the migration script, about 100.
- **Untested:** level 2 from a clone, and the first row as a whole. The PoC ran its mounts, boot and restart, with a published file.

<a id="who-becomes-root"></a>
## The price: what the registry's writer gets

**Decided: the price of level 1 is accepted.** Level 2 was not chosen because the PoC showed that publishing the file [adds more logic than it removes](#balance); the user gave no word on its price. One command that fetches the newest takes what the registry says at that moment. **Both level 1 and level 2 cost security against today**; level 2 costs more.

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

**By the user's decision: mounts from disk, images by moving tags, nothing published.** Which tag is [open](#which-tag). We had recommended the same with digests from the archive. The tags bring what that lacked, the one command:

| | Digests from the archive | **Moving tags (decided)** | Level 2, the file published |
|---|---|---|---|
| An update of images | archive and `./install.sh` | **one command**, with `--pull always` | one command |
| A change of the compose file | `install-host.sh` | `install-host.sh`; **the command does not say so**, whichever tag | the same one command |
| Who writes the registry gets | nothing | **the sandbox and its secrets** | root on the host |
| Simpler | about −150 lines | about the same, not counted | about −80, two ways to get the file |
| Our units | the broker's two | the broker's two | the broker's two |
| Run in the PoC | its parts | its parts, **the tags not** | yes, but for ghcr.io and a clone |

**In steps:**

1. **The home copies move** [to a place of their own](findings/01-stack-py.md#homes), **first**: without that, subpath mounts are not safe ([lab/041](../../lab/041-mounts-led-elsewhere/README.md)).
2. **Mounts from disk.** Files where they lie, the volume by subpath, the host's values in `.env`. `claude-sandbox-stack.service` goes, by [the migration](migration.md).
3. **Tags.** The compose file and `install.sh` name the images by the moving tag that the user picks ([open](#which-tag)). [What that asks for](decisions.md#what-the-decided-path-asks-for-besides).
4. **Beside it:** [one base for the three images](findings/05-image-per-service.md#a-cheaper-gain-one-base). No image for each service.

A short PoC of the tags (ASM-81) and of [the start order](findings/07-late-address.md) (ASM-80) fits before step 2; one host can do both.

```mermaid
flowchart LR
  inst["install-host.sh"] --> etc["/etc/claude-sandbox: compose file, .env"]
  cmd["sudo docker compose up -d --pull always"] --> etc
  ci["CI: moves the images' tag"] --> reg[("ghcr.io: images")]
  etc -- "tags" --> reg
  reg --> eng["Docker: changes only what differs"]
  eng --> stack["the stack; Docker restarts it at a boot"]
  var["/var/lib/claude-sandbox: keys, files"] -- mounted --> stack
  brk["broker: two systemd units, as today"] --> stack
```

**Trade-offs, said plainly**

- The registry's writer gets the sandbox and its secrets at the next update. Accepted.
- After a release with another compose file the command does not say that `install-host.sh` is due. What it does instead depends on [the tag](#which-tag).
- An update can fall between the moves of two tags.
- A taken port is reported by Docker's own message, and a stranger's container with our label is left where it is. Accepted.
- Whoever stops a container by hand finds it stopped after a boot.
- Where install-host.sh is cut short between removing the containers and bringing them back, a boot no longer repairs it; the command does ([lab/047](../../lab/047-docker-restart-sysbox/README.md)).
- run.sh stays the version of the unpacked archive, and says so where an operation no longer fits (SVC-49). Old images stay until something removes them.

## Recommendation, with OpenShell in mind

**The same.** The mounts from disk carry over whole. Level 2 is how OpenShell itself is deployed, so a decision for that move would be a reason to look at publishing again. It adds two **don'ts**: do not put the broker into a container now, and do not split images by service; both are decided
anew, or thrown away, by such a move. [Why](findings/06-openshell.md).

<a id="questions"></a>
## Questions only the user can answer

| # | Question | Our recommendation |
|---|---|---|
| 1 | **A late address: is it enough that the web UI's container alone stays down and somebody runs the command again?** A loop in its image cannot help ([why](findings/07-late-address.md)) | yes: start it last, after a small PoC |
| 2 | **Which moving tag: `main`, or one for each template version?** [Compared below](#which-tag) | one for each template version |
| 3 | How should somebody learn that a release needs `install-host.sh`, now that no guard says so? | a line in the web UI's General (WEB-335) |
| 4 | Who removes old images after the one command? | nobody; `docker image prune` now and then |

<a id="which-tag"></a>
### Which moving tag

The user decided on moving tags, not on which. The second is **our proposal** (inference).

| | `main`, as CI moves it today (CI-33) | One for each template version, `:v11` say |
|---|---|---|
| Work in CI | none | a second tag, moved only while the template's version is 11 |
| After a release with another compose file, on a host that still has the old one | **new images on a file that they may not fit**: a missing mount, variable or container can leave services down | **nothing new arrives**, the weekly security updates included; what runs goes on |
| Is it said? | no; seen only where something breaks | no; not seen at all |

We propose the second: a stack that stands still is better than one that breaks at an update. It needs question 3 answered with it. `main` is simpler, and good enough if whoever updates also looks whether the compose file has changed.

<a id="assumptions"></a>
## Assumptions and the PoC's verdicts

[What of it carries over to the decided path](decisions.md#carries-over). Two are new and `untested`.

Run on 2026-12-30 with the real images on stand-in hosts ([lab/level2](../../lab/level2/README.md)), merged with pull request #583.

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
| **ASM-81** | the one command with moving tags | `untested` | [02](findings/02-mechanisms.md) |
| **ASM-80** | the published container started last | `untested` | [07](findings/07-late-address.md) |
| ASM-63 | one base for the images | `untested` | [05](findings/05-image-per-service.md) |
| ASM-61, ASM-62 | only for level 3 | `untested` | [04](findings/04-broker-container.md) |
| ASM-64 | only for a move to OpenShell | `untested` | [06](findings/06-openshell.md) |

Without an ID: no unit of ours but the broker's two, **confirmed** ([lab/043](../../lab/043-no-other-unit/README.md)); that `up --wait` needs Compose 5.8.1, **refuted**, 5.7.1 is enough ([lab/049](../../lab/049-wait-one-shot/README.md)).

**Still untested:** moving tags; an installation from a clone, whose images are built on the machine (STK-39); a migration while a run is open; publishing to ghcr.io from CI (not needed any more); a physical machine.

**Confidence:** high that the mounts from disk work and that the unit can go; medium for the numbers of lines, whose larger part is counted and the rest estimated.
