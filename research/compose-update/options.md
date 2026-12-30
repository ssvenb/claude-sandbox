**Feasibility:** doable

# Options and recommendation

**Decided** ([decisions](decisions.md)): mounts from disk, no published file, **versions `<major>.<minor>.<bugfix>`: the compose file names the version, `install-host.sh` brings the stack up at its end, and a bugfix needs no new file**. The file names the moving tag `X.Y`, without a digest. It is worked out in [08](findings/08-release-numbers.md), [09](findings/09-version-on-host.md) and [10](findings/10-interfaces.md), and summed up [below](#recommendation).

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
- **The decided path starts from the first row.** With the user's versions it comes to **about −130 to −145**, by the count of the third PoC's patch, not to −215 as this page had it ([counted](findings/09-version-on-host.md#balance)). The table above is the older estimate.
- **Both numbers assume** the sysctl for the late address (about 3 lines, decided against), no snapshot around Docker's restart, and that the port check and the removal of strangers go. Each of these that is kept makes the gain smaller. Keeping the last two is about 35 lines of today's code (our count).
- Once, and then deleted: the migration script, about 100.
- **Untested:** level 2 from a clone. The first row was run in its decided form, with versions ([lab/065 to 070](../../lab/level2/README.md#balance-of-the-decided-form)).

<a id="who-becomes-root"></a>
## The price: what the registry's writer gets

**Decided: the price of level 1 is accepted**, when the images were to come by a moving tag. A bugfix that arrives by a command has the same price. **Decided for that too.** A digest would take it away, and the bugfix with it ([09](findings/09-version-on-host.md#digest)). Level 2 was not chosen because the PoC showed that publishing the file [adds more logic than it removes](#balance); the user gave no word on its price. One command that fetches the newest takes what the registry says at that moment. **Both level 1 and level 2 cost security against today**; level 2 costs more.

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

The scheme is the user's, and so is by now this form of it ([decisions](decisions.md)):

- **Each image has two tags:** `1.4.2`, which stays, and `1.4`, which CI moves to the newest bugfix. **The file names `1.4`, without a digest**, and says `pull_policy: always`.
- **CI works the version out** from the last GitHub release and the files changed since. `VERSION`, one line, raises the major by hand.
- **A minor is a change below [a list of nine entries](findings/10-interfaces.md#list)**: what `install-host.sh` puts on the host, and the services' contracts. One small extraction, the jobs' kinds. What the list cannot see, the author raises by hand.
- **No further guard.** The first release is `0.1.0`.

**A bugfix:**

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
```

**A minor or a major:** the newest archive, `sudo ./install-host.sh --user NAME`, which ends with the command above; and `./install.sh` for whoever uses `run.sh` ([in full](findings/09-version-on-host.md#commands)).

| | The tag `main` (withdrawn) | One counter for all releases (our advice before) | **The user's versions (decided)** |
|---|---|---|---|
| A security update | one command | archive, `install-host.sh` | **one command** |
| A release that changes the file | the same command, **and it breaks** | archive, `install-host.sh` | archive, `install-host.sh` |
| Images that do not fit the file | can arrive | cannot | **not by a minor**; by a bugfix only if the list misses something |
| Containers made anew | those whose image changed | all 12 | a bugfix: those whose image changed. A minor: all 12 |
| Who writes the registry gets, at an update | the sandbox and its secrets | the same, nothing with digests | the sandbox and its secrets |
| Security updates without doing anything about the file | always | never | **until the next minor** |
| Lines, about | −200 (estimate) | −240 (estimate) | **−130 to −145** (host's part counted; −215 by the estimate that the other two rest on) |
| Our units | the broker's two | the broker's two | the broker's two |

**In steps:**

1. **The home copies move** [to a place of their own](findings/01-stack-py.md#homes), **first**: without that, subpath mounts are not safe ([lab/041](../../lab/041-mounts-led-elsewhere/README.md)).
2. **Mounts from disk.** Files where they lie, the volume by subpath, the host's values and the options in the one file. `claude-sandbox-stack.service` goes, by [the migration](migration.md). The web server's container starts last.
3. **CI makes the versions** ([08](findings/08-release-numbers.md)), after the jobs' kinds have a file of their own ([10](findings/10-interfaces.md)); the file names the minor, and `install-host.sh` ends with the command ([09](findings/09-version-on-host.md)).
4. **Beside it:** [one base for the three images](findings/05-image-per-service.md#a-cheaper-gain-one-base). No image for each service.

The third PoC ran steps 1 to 3 in a patched copy of the product, but for GitHub itself (ASM-96). **They are to be built** (decided), with [one merged compose file](findings/09-version-on-host.md#one-file).

```mermaid
flowchart LR
  ci["CI"] -- "1.4.3, and 1.4 moved to it" --> reg[("ghcr.io: four images")]
  ci -- "each release" --> arc["GitHub release: the archive"]
  arc -- "a minor or a major" --> inst["sudo install-host.sh"]
  inst -- "writes the tag 1.5 and the kept options" --> etc["/etc/claude-sandbox/compose.yml"]
  inst --> brk["broker: two systemd units, as today"]
  inst -- "at its end" --> cmd["sudo docker compose up -d"]
  you["a bugfix: by hand"] --> cmd
  cmd --> etc
  cmd -- "fetches the tag" --> reg
  cmd --> stack["the stack; Docker restarts it at a boot, and fetches nothing"]
  brk --> stack
```

**Trade-offs, said plainly**

- **Nothing updates by itself.** Without a unit, a timer or a container with Docker's socket somebody has to run the command. A restart or a boot is not enough.
- **`1.4` gets no security updates once `1.5` is out**, and the command does not say so.
- **The rule for minors goes by paths.** It calls some changes a minor that are none (a comment in a contract), and does not see a change in the form of an answer, a chat event or a field inside an argument.
- **A minor restarts the whole stack.** Open runs go on, but the web UI is away for about 11 s and the sandbox service for about 5 s ([lab/066](../../lab/066-minor-update/README.md)).
- The registry's writer gets the sandbox and its secrets at the next bugfix.
- At a minor, and at a bugfix of the web server, without the web UI's address there (a VPN that is down) the web UI is down until the command is run again ([lab/051](../../lab/051-web-server-last/README.md)).
- A taken port is reported by Docker's own message, and a stranger's container with our label is left where it is. Accepted.
- Whoever stops a container by hand finds it stopped after a boot.
- Where install-host.sh is cut short between removing the containers and bringing them back, a boot no longer repairs it; the command does ([lab/047](../../lab/047-docker-restart-sysbox/README.md)).
- run.sh stays the version of the unpacked archive, and says so where an operation no longer fits (SVC-49). Old images stay until somebody removes them ([one command](findings/09-version-on-host.md#what-else-touches-the-images)).

## Recommendation, with OpenShell in mind

**The same.** The mounts from disk carry over whole. Level 2 is how OpenShell itself is deployed, so a decision for that move would be a reason to look at publishing again. It adds two **don'ts**: do not put the broker into a container now, and do not split images by service; both are decided
anew, or thrown away, by such a move. [Why](findings/06-openshell.md).

<a id="questions"></a>
## The questions, answered

| # | Question | The user's answer |
|---|---|---|
| 1 | Is the digest given up, so that a bugfix can arrive by one command? | **yes**; a host can be pinned by hand |
| 2 | Is `docker compose up -d` automatic enough? | **yes** |
| 3 | Is [the list](findings/10-interfaces.md#list) what is meant by interface directories? | **yes**, every fix of the broker being a minor |
| 4 | Is it enough that an author raises the minor by hand for what the list cannot see: **the fields inside an argument**, the form of an answer, a chat event? | **yes**: no guard test, no check in the image |
| 5 | How does somebody learn of a new minor? | GitHub's mails for releases (default) |
| 6 | What is the first release? | **`0.1.0`** |
| 7 | May old images stay? | until somebody runs `docker image prune` (default) |
| 8 | Is it tried on a real machine first? | **no**; [the unexplained fault](decisions.md#docker-init) stays open |

After the third PoC the user decided on what it had left to them: [8 to 11](decisions.md). None is left open.

For the owner to do, once: switch on "Enable release immutability" in the repository's settings when CI makes a release each time.

<a id="which-tag"></a>
### Which moving tag

**No longer asked.** `main` or one for each template version was open until 2026-12-30, when the user chose versions, after seeing what lab/050 (f) showed of `main` with an older file.

<a id="assumptions"></a>
## Assumptions and the PoCs' verdicts

What carries over to the decided path: [from the first PoC](decisions.md#carries-over), [from the second](findings/09-version-on-host.md#carries-over). The third ran the decided path itself; of its eight assumptions ASM-96 alone is `untested`.

Run on 2026-12-30 with the real images on stand-in hosts ([lab/level2](../../lab/level2/README.md)), merged with pull requests #583 (040 to 049), #589 (050, 051) and #600 (065 to 072).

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
| ASM-94 | a minor: `install-host.sh` brings the whole stack to it, an open run beside it | `doable` ([lab/066](../../lab/066-minor-update/README.md)): the web UI away about 11 s, the sandbox service about 5 s | [09](findings/09-version-on-host.md) |
| ASM-95 | `install.sh` and a new run bring no older image back | `doable` ([lab/067](../../lab/067-no-older-image/README.md)) | [09](findings/09-version-on-host.md) |
| **ASM-96** | CI makes a release at GitHub | `untested` | [08](findings/08-release-numbers.md) |
| ASM-97 | a clone's file and update | `doable` ([lab/069](../../lab/069-install-from-clone/README.md)) | [09](findings/09-version-on-host.md) |
| ASM-98 | the weekly build releases no image of older inputs | `doable` ([lab/072](../../lab/072-weekly-older-inputs/README.md)), with stand-ins for `docker` and `gh`; the release's job was not run after it | [08](findings/08-release-numbers.md) |
| ASM-100 | a bugfix by the plain command | `doable` ([lab/065](../../lab/065-bugfix-update/README.md)) | [09](findings/09-version-on-host.md) |
| ASM-101 | CI's program gives the right versions | `doable` ([lab/071](../../lab/071-version-program/README.md)), with a stand-in for GitHub | [08](findings/08-release-numbers.md) |
| ASM-102 | a bugfix's images fit the older host's part | `doable` ([lab/070](../../lab/070-bugfix-on-older-host/README.md)), for one pair of commits | [10](findings/10-interfaces.md) |
| ASM-63 | one base for the images | `untested` | [05](findings/05-image-per-service.md) |
| ASM-61, ASM-62 | only for level 3 | `untested` | [04](findings/04-broker-container.md) |
| ASM-64 | only for a move to OpenShell | `untested` | [06](findings/06-openshell.md) |

Without an ID: no unit of ours but the broker's two, **confirmed** ([lab/043](../../lab/043-no-other-unit/README.md)); [the migration in its new order](migration.md#order), a run open, cut short after every step without a boot and begun again, **confirmed** ([lab/068](../../lab/068-migration-order/README.md)); that `up --wait` needs Compose 5.8.1, **refuted**, 5.7.1 is enough ([lab/049](../../lab/049-wait-one-shot/README.md)).

**Still untested:** CI making a release at GitHub (ASM-96); the one merged compose file; `make-way` and `back` as the lab's copy has them; the migration of an installation from a clone; a physical machine. **Unexplained:** the cause of [the `docker-init` fault](decisions.md#docker-init).

**Confidence:** high that the mounts from disk work and that the unit can go; high for both updates on stand-in hosts; medium for the numbers of lines, whose larger part is counted and the rest estimated, and for the merged file, which nobody has run.
