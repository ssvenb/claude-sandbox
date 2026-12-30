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
| **Who can become root by a release** | who writes the GitHub release, when root runs install-host.sh | as today: the registry alone gives nobody root | who writes the registry, at every update | the same as 2 |
| **Requirement IDs whose text changes** ([list](affected-ids.md)) | — | about 25 | about 45 | about 55 |
| **Work** | — | medium | medium to large: the file is rendered in CI | large: 2, and [four more pieces](findings/04-broker-container.md#the-work) |
| **OpenShell later** | — | a little harder | **easier** | neither |

How often each part changes says little yet: since the stack reached `main` on 2026-12-29 one commit changed the broker and none the compose template. During its making the template's version went from 1 to 11 within four days.

<a id="who-becomes-root"></a>
## The price of level 2: who becomes root

**This is the point to decide.** Compose applies a file as written ([trust]); a file from the registry can ask for `privileged` and the host's disk, and root runs it.

- **Today and at level 1** the registry decides only what runs *inside* containers that root's file has confined. Whoever takes over the registry gets the sandbox's secrets, not the host.
- **At level 2** they get the host with the next update. Only CI on the default branch and the owner can write there (CI-38), much as with the release archive today, whose `install-host.sh` runs as root. But it happens at each update and nobody sees a script first.
- **What softens it:** a digest in place of `:main`, looked at before it is changed. That makes an update two steps. One command and a look before it do not go together.

## Recommendation, without OpenShell

**Level 2, with the broker left as it is.** It is the lowest level that meets the user's goal: at level 1 every new service, mount or network brings back the second command, and nothing says so well.
Level 3 adds only the rare broker change, for the most work.

**In steps, each useful alone:**

1. **Mounts from disk.** Files where they lie, the volume by subpath, the host's values in `.env`. `claude-sandbox-stack.service` goes. This is level 1's base, and the bulk of the gain.
2. **The file from the registry**, included by root's small local file, with the guard. `install.sh` stays for the first installation and for changing options.
3. **Beside it:** [one base for the three images](findings/05-image-per-service.md#a-cheaper-gain-one-base). No image for each service.

If the user does not accept [the price](#who-becomes-root), stop after step 1: that is level 1, and the safest of all.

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

- The registry becomes as sensitive as root ([above](#who-becomes-root)).
- **run.sh is not updated.** It stays the version of the unpacked archive. Where an operation no longer fits, it says so (SVC-49), and a new archive is needed.
- A changed secret, a taken port and a stranger's container are noticed less well than by `stack.py` ([findings/01](findings/01-stack-py.md)).
- Old images stay until something removes them; today install.sh does (STK-13). The broker could.
- Whoever stops a container by hand finds it stopped after a boot.

## Recommendation, with OpenShell in mind

**The same, and firmer.** Level 2 is how OpenShell itself is deployed, and steps 1 and 2 carry over whole. It adds two **don'ts**: do not put the broker into a container now, and do not split images by service; both are decided
anew, or thrown away, by such a move. Should the user choose level 1 for its safety, the move is a little harder, not blocked. [Why](findings/06-openshell.md).

## Questions only the user can answer

| # | Question | What it decides |
|---|---|---|
| 1 | May whoever can write to our registry become root on the machine at an update? | level 2, or level 1 |
| 2 | Should a changed option (`./install.sh` with another flag) also bring the newest release, or keep the one that runs? | whether the broker goes by the snapshot |
| 3 | Is it fine that run.sh stays old until a new archive is unpacked? | whether run.sh needs a way of its own |

<a id="assumptions"></a>
## Assumptions for a PoC

In this order. The first three decide steps 1 and 2.

| ID | In short | On |
|---|---|---|
| ASM-54 | the real stack runs without `stack.py up` | [02](findings/02-mechanisms.md) |
| ASM-55 | it comes up after a real boot | [03](findings/03-boot-and-restart.md) |
| ASM-58 | an update leaves a running session alone, and changes only what differs | this page |
| ASM-57 | CI publishes the file, root fetches it without a login | [02](findings/02-mechanisms.md) |
| ASM-56, ASM-59, ASM-60 | late address; Docker's restart; a network that is gone | [03](findings/03-boot-and-restart.md), [02](findings/02-mechanisms.md) |
| ASM-63 | one base for the images | [05](findings/05-image-per-service.md) |
| ASM-61, ASM-62 | only for level 3 | [04](findings/04-broker-container.md) |
| ASM-64 | only for a move to OpenShell | [06](findings/06-openshell.md) |

**Confidence:** high that level 2 works as a mechanism (tried with stand-ins); medium for our real containers and a real boot.
