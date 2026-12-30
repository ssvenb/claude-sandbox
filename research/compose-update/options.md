**Feasibility:** open

# Options and recommendation

The command is the same at every level: `sudo docker compose -f /etc/claude-sandbox/compose.yml up -d` (level 1 adds `--pull always`).
At every level it needs the stack's mounts on disk first ([findings/01](findings/01-stack-py.md)); that is also what lets the unit go.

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
| **Work** | — | medium | medium to large: the file is rendered in CI | large: 2, and [four more pieces](findings/04-broker-container.md#the-work) |
| **OpenShell later** | — | a little harder | **easier** | neither |

How often each part changes says little yet: since the stack reached `main` on 2026-12-29 one commit changed the broker and none the compose template. During its making the template's version went from 1 to 11 within four days.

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

## Recommendation, without OpenShell

**Level 2, with the broker left as it is.** It is the lowest level that meets the user's goal: at level 1 every new service, mount or network brings back the second command, and nothing says so well.
Level 3 adds only the rare broker change, for the most work.

**In steps, each useful alone:**

1. **Mounts from disk.** Files where they lie, the volume by subpath, the host's values in `.env`. The agents' home copies get [a place of their own](findings/01-stack-py.md#homes) in the volume first. `claude-sandbox-stack.service` goes. Images still come by digest, so the registry gains nothing by this step.
2. **The file from the registry**, included by root's small local file, with the guard. `install.sh` stays for the first installation and for changing options.
3. **Beside it:** [one base for the three images](findings/05-image-per-service.md#a-cheaper-gain-one-base). No image for each service.

**If the user does not accept [the price](#who-becomes-root)**, two ways are left. *Level 1* keeps the host out of the registry's reach, but not the sandbox's secrets. *Step 1 alone, with digests*, leaves the registry as powerless as today: the unit is gone,
and an update is two steps, the new digests and then the command. That is the safest, and it is not the one command.

```mermaid
flowchart LR
  ci["CI: renders the file, digests in it"] --> reg[("ghcr.io: file and images")]
  cmd["sudo docker compose up -d"] --> etc["/etc/claude-sandbox: small file, .env, host.yml"]
  etc -- include --> reg
  reg -- "guard passes" --> eng["Docker: changes only what differs"]
  eng --> stack["the stack; Docker restarts it at a boot"]
  var["/var/lib/claude-sandbox: keys, files"] -- mounted --> stack
  brk["broker: two systemd units, as today"] -- "late address, options" --> stack
```

**Trade-offs, said plainly**

- The registry becomes as sensitive as root ([above](#who-becomes-root)); today it decides nothing by itself.
- **run.sh is not updated.** It stays the version of the unpacked archive. Where an operation no longer fits, it says so (SVC-49), and a new archive is needed.
- A changed secret, a taken port and a stranger's container are noticed less well than by `stack.py` ([findings/01](findings/01-stack-py.md)).
- Old images stay until something removes them; today install.sh does (STK-13). The broker could.
- Whoever stops a container by hand finds it stopped after a boot.

## Recommendation, with OpenShell in mind

**The same, and firmer.** Level 2 is how OpenShell itself is deployed, and steps 1 and 2 carry over whole. It adds two **don'ts**: do not put the broker into a container now, and do not split images by service; both are decided
anew, or thrown away, by such a move. Should the user choose level 1, the move is a little harder, not blocked. [Why](findings/06-openshell.md).

## Questions only the user can answer

| # | Question | What it decides |
|---|---|---|
| 1 | What may whoever can write to our registry get at an update: root on the machine, the sandbox with its secrets, or nothing, as today? | level 2, level 1, or digests and an update in two steps |
| 2 | Should a changed option (`./install.sh` with another flag) also bring the newest release, or keep the one that runs? | whether the broker goes by the snapshot |
| 3 | Is it fine that run.sh stays old until a new archive is unpacked? | whether run.sh needs a way of its own |

<a id="assumptions"></a>
## Assumptions for a PoC

In this order. The first four decide steps 1 and 2.

| ID | In short | On |
|---|---|---|
| ASM-54 | the real stack runs without `stack.py up` | [02](findings/02-mechanisms.md) |
| ASM-65 | no container can lead another's mount elsewhere, once the home copies have moved | [01](findings/01-stack-py.md) |
| ASM-55 | it comes up after a real boot | [03](findings/03-boot-and-restart.md) |
| ASM-58 | an update leaves a running session alone, and changes only what differs | this page |
| ASM-57 | CI publishes the file, root fetches it without a login | [02](findings/02-mechanisms.md) |
| ASM-56, ASM-59, ASM-60 | late address; Docker's restart; a network that is gone | [03](findings/03-boot-and-restart.md), [02](findings/02-mechanisms.md) |
| ASM-63 | one base for the images | [05](findings/05-image-per-service.md) |
| ASM-61, ASM-62 | only for level 3 | [04](findings/04-broker-container.md) |
| ASM-64 | only for a move to OpenShell | [06](findings/06-openshell.md) |

**Confidence:** high that level 2 works as a mechanism (tried with stand-ins); medium for our real containers and a real boot.
