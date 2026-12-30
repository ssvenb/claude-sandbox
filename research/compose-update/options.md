**Feasibility:** doable

# Options and recommendation

The command is the same at every level: `sudo docker compose -f /etc/claude-sandbox/compose.yml up -d` (level 1 adds `--pull always`).
At every level it needs the stack's mounts on disk first ([findings/01](findings/01-stack-py.md)); that is also what lets the unit go.
**That first step can stand alone**, with nothing published, and is what is [recommended](#recommendation) now.

| | Today | 1. Images | 2. Images and file | 3. Broker too |
|---|---|---|---|---|
| **An update is** | archive, `install.sh`, at times `install-host.sh` | one command | one command | one command |
| **Still needs `install-host.sh`** | a change of the file or the broker | the same | a change of the broker, or a new thing on the host | Docker, Sysbox |
| **Says so when that is due** | yes (STK-09) | only by a tag for each template version: the update then silently brings nothing new | **yes**, before anything is touched ([E8](experiments/compose.md#e8)) | yes |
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
- **Both numbers assume** the sysctl for the late address, no snapshot around Docker's restart, and that the port check and the removal of strangers go. Each of these that is kept makes the gain smaller. Keeping the last two is about 35 lines of today's code (our count).
- Once, and then deleted: the migration script, about 100.
- **Untested:** level 2 from a clone, and the first row as a whole. The PoC ran its mounts, boot and restart, with a published file.

<a id="who-becomes-root"></a>
## The price: what the registry's writer gets

**This is the point to decide.** One command that fetches the newest takes what the registry says at that moment. **Both level 1 and level 2 cost security against today**; level 2 costs more.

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

**For the user to decide, not decided: mount from disk, and publish nothing for now.** Before the PoC this page recommended level 2. The PoC shows that level 2 works, and also that by the user's own aim, a simpler project, its second half does not pay.

| | Mounts from disk, nothing published (recommended) | Level 2, the file published |
|---|---|---|
| Simpler | about −150 lines, one way to get the file | about −80, two ways |
| Our units | the broker's two | the broker's two |
| **An update** | **as today**: the archive and `./install.sh`, with `install-host.sh` when the file or the broker changes | **one `docker compose` command**, also when the file changes; from an archive's installation alone |
| Who writes the registry | gets nothing, as today | gets root on the host at the next update |
| Shown | its parts, by the PoC | by the PoC, but for CI with ghcr.io, and a clone |

**Its price: it does not bring the one command for an update**, the question this topic began with. `docker compose up -d` then starts and repairs the stack, and fetches nothing newer. If that one command is worth 70 lines, a second way and [the registry's writer as root](#who-becomes-root), level 2 is the choice.
Nothing is lost by waiting: it is a step on top of the first.
*Level 1* lies between: one command as long as only images change, for the sandbox's secrets to the registry's writer. The PoC did not count it.

**In steps:**

1. **Mounts from disk.** The agents' home copies move [to a place of their own](findings/01-stack-py.md#homes) **first**: without that, subpath mounts are not safe ([lab/041](../../lab/041-mounts-led-elsewhere/README.md)). Files where they lie, the volume by subpath, the host's values in `.env`. `claude-sandbox-stack.service` goes, by [the migration](migration.md).
2. **Only if the user wants the one command:** the file from the registry, included by root's small local file, with the guard; the second way for a clone; Compose 5.7.1 or later. First run the publishing once in a workflow (ASM-57).
3. **Beside it:** [one base for the three images](findings/05-image-per-service.md#a-cheaper-gain-one-base). No image for each service.

```mermaid
flowchart LR
  inst["archive or clone: install-host.sh, install.sh"] --> etc["/etc/claude-sandbox: compose file, .env"]
  etc --> eng["Docker: changes only what differs"]
  eng --> stack["the stack; Docker restarts it at a boot"]
  var["/var/lib/claude-sandbox: keys, files"] -- mounted --> stack
  brk["broker: two systemd units, as today"] --> stack
  ci["CI publishes the file"] -. "only with step 2" .-> etc
```

**Trade-offs, said plainly**

- A changed secret, a taken port and a stranger's container are noticed less well than by `stack.py` ([findings/01](findings/01-stack-py.md)).
- Whoever stops a container by hand finds it stopped after a boot.
- Where install-host.sh is cut short between removing the containers and bringing them back, a boot no longer repairs it; the command does ([lab/047](../../lab/047-docker-restart-sysbox/README.md)).
- With step 2 only: the registry becomes as sensitive as root; run.sh stays the version of the unpacked archive, and says so where an operation no longer fits (SVC-49); and old images stay until something removes them, which install.sh does today (STK-13).

## Recommendation, with OpenShell in mind

**The same.** The mounts from disk carry over whole. Level 2 is how OpenShell itself is deployed, so a decision for that move would be a reason to publish the file then. It adds two **don'ts**: do not put the broker into a container now, and do not split images by service; both are decided
anew, or thrown away, by such a move. [Why](findings/06-openshell.md).

<a id="questions"></a>
## Questions only the user can answer

| # | Question | Our recommendation | What it decides |
|---|---|---|---|
| 1 | **Publish the compose file, or not?** An update by one command, for about 70 lines more, a second way for clones, and root on the machine for whoever can write to our registry | not now | step 2 |
| 2 | **A web UI at an address that comes late (a VPN's): the sysctl line, the broker's loop, or neither?** The loop alone leaves 8 containers down when an update runs without the address; the sysctl lets any program of the machine bind an address that it does not have ([compared](findings/03-boot-and-restart.md#late)) | the sysctl | STK-31 |
| 3 | **May the check for a taken port go?** STK-17 promises a message that names the port and whose it is; today it comes before Compose runs. Docker's own comes only at the start, after containers were replaced | yes, for simplicity; it is a real loss at a first installation | STK-17 |
| 4 | **May the removal of foreign containers with our project's label go?** SEC-121 promises it, so that none stands in for a service. The broker makes none (SEC-119), so only somebody with root could | yes | SEC-121 |
| 5 | With a published file only: should a changed option also bring the newest release? Is it fine that run.sh stays old until a new archive is unpacked? Who removes old images? | — | step 2 |

3 and 4 can be kept where our own program calls Compose (install.sh, install-host.sh), not where somebody types the command (inference).

<a id="assumptions"></a>
## Assumptions and the PoC's verdicts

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
| ASM-63 | one base for the images | `untested` | [05](findings/05-image-per-service.md) |
| ASM-61, ASM-62 | only for level 3 | `untested` | [04](findings/04-broker-container.md) |
| ASM-64 | only for a move to OpenShell | `untested` | [06](findings/06-openshell.md) |

Without an ID: no unit of ours but the broker's two, **confirmed** ([lab/043](../../lab/043-no-other-unit/README.md)); that `up --wait` needs Compose 5.8.1, **refuted**, 5.7.1 is enough ([lab/049](../../lab/049-wait-one-shot/README.md)).

**Still untested:** level 2 from a clone, whose images are built on the machine (STK-39); a migration while a run is open; publishing to ghcr.io from CI; a physical machine.

**Confidence:** high that the mounts from disk work and that the unit can go; medium for the numbers of lines, whose larger part is counted and the rest estimated.
