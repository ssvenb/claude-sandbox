**Feasibility:** no assumptions

# Affected requirement IDs

Swept on 2026-12-30 at `3fe72bbc` for the unit, the compose file, root's program, `stack.up`, the list of digests and the IDs that cite these. A cross means that the text would have to change. Whether a wording is really
touched is **inference**; the list may miss an ID that says the same in other words.

| ID | What changes | 1 | 2 | 3 |
|---|---|---|---|---|
| **The unit** | | | | |
| STK-03, STK-27 | no unit; Docker's restart policy; no start before the first options | x | x | x |
| INST-158 | the stack's unit goes (3: the broker's too) | x | x | x |
| INST-151, INST-154 | removed and brought back by Compose, from a snapshot | x | x | x |
| SVC-08 | the message names `systemctl status claude-sandbox-stack.service` | x | x | x |
| SVC-05 | "need systemd": true for the broker only (3: no more) | x | x | x |
| **Images and update** | | | | |
| STK-05 | digests handed over by install.sh → a tag (1), the file (2) | x | x | x |
| STK-06 | who makes containers anew, who waits | x | x | x |
| STK-07 | takes effect "with the next `./install.sh`" | x | x | x |
| STK-09 | the version's check → tag (1), guard (2); for a clone it stays | x | x | x |
| STK-13 | who removes old images | x | x | x |
| STK-15, STK-17, STK-35 | checks before the change that Compose does not make | x | x | x |
| STK-28, SEC-122 | `images` is no option any more | x | x | x |
| STK-39 | a clone: the file and images are local, by a second way at level 2 (untested) | x | x | x |
| WEB-335 | the commands that General shows | x | x | x |
| INST-88, INST-161 | words around `stack.up` | x | x | x |
| **The file** | | | | |
| STK-01, STK-02 | what `/etc/claude-sandbox/compose.yml` is | x | x | x |
| STK-31 | no loop and no sysctl; the web server started last, and by a command | x | x | x |
| SEC-108 | "on the compose file … alone", root's own | | x | x |
| SEC-109 | opened and staged by root's program → a volume's subpath, and no container may write where another's mount lies | x | x | x |
| STK-21, SEC-128 | the volume's table: the home copies beside `agent/` | x | x | x |
| SEC-121 | strangers: Compose does not look, so their removal is given up | x | x | x |
| SEC-146, CMP-14 | manifests checked and rendered in CI too; for a clone still by install-host.sh | | x | x |
| INST-90, INST-95, SVC-07, SVC-52 | words on the compose file | | x | x |
| STK-14 | the test's subject is the published file; the mounts' new form | x | x | x |
| STK-33, CI-49, CI-50, CI-56 | the archive's list; a further artifact, made last | | x | x |
| CI-38 | the job that writes the registry decides what runs (1), and makes root's file (2) | x | x | x |
| STK-29, SEC-99, SEC-110 | only with a preparing container: who makes the keys, a container of root's | | (x) | x |
| INST-08 | Compose 5.7.1 or later ([enough](../../lab/049-wait-one-shot/README.md)) | | x | x |
| **The broker** | | | | |
| SEC-111, SEC-123, SEC-124 | Docker's socket and the stack's socket in a container | | | x |
| STK-08, SEC-125, SEC-136 | what answers them, and a stack that replaces its broker | | | x |
| SEC-105, SEC-118 | how a mount is handed to Docker | | | x |
| INST-144, INST-145 | where the address range is kept | | | x |
| SVC-38, RTM-16 | what the broker's own replacement may interrupt | | | x |

**The path [decided](decisions.md)** (mounts from disk, versions `<major>.<minor>.<bugfix>`, nothing published) is nearest to column 1. It differs from it, as worked out ([08](findings/08-release-numbers.md), [09](findings/09-version-on-host.md), [10](findings/10-interfaces.md)):

| ID | What changes |
|---|---|
| STK-05 | the file names each image's tag; install.sh hands over none |
| STK-06 | a minor makes every container anew, a bugfix those whose image changed |
| STK-01, STK-02, STK-28 | one merged `compose.yml` with the options in it, so no longer the template's text alone; `install-host.sh` writes the kept options anew |
| STK-07, STK-27 | `install-host.sh` brings the stack up at its end, but not before there are options |
| STK-09 | the check of the template's version stays for a clone only (decided) |
| STK-13 | **dropped** (decided): `install.sh` removes no old images |
| STK-31 | the web server started last, no loop, no sysctl |
| STK-33, STK-39 | "the archive's list"; a clone is told by the missing version |
| WEB-335 | the command for a bugfix, those for a minor |
| CI-32, CI-46 | two tags more for each image, made by the release's job |
| CI-33, CI-35, CI-41, CI-42 | stay: `main` is CI's own memory |
| CI-47, CI-48 | the weekly build pushes also where the inputs differ from `main`'s; it makes a bugfix; if one image fails there is none |
| CI-49, CI-50, CI-56 | a GitHub release for each version, in place of one whose archive is replaced; no `images.json` |
| CI-38, CI-51 | one job that writes both the registry's tags and the releases, and builds nothing |

**New:** what each part of a version means and what sets it, the list of paths, `VERSION`.

**Behaviour given up by decision, not only reworded:** STK-13, STK-17's message, SEC-121's removal of foreign containers, and of STK-31 that the web server comes by itself once its address is there ([what instead](findings/07-late-address.md)).

**New requirements** (levels 1 to 3): the one command and what it leaves alone; the guard's message; that what ran goes on where an update is refused. At level 2 also: who may publish the file.

**Not touched:** SEC-17. The command is root's.

## ARCHITECTURE.md

Not changed; proposals only. "Host processes" (the unit in the picture), "The stack" (Starts, Restart and update, A change of the stack itself, What makes a container anew, the paragraph on `/run/claude-sandbox-stack`), "The stack's options", "The stack's
secrets", "From the registry" (Install and update). In `src/broker/spec/ARCHITECTURE.md`: "Docker's own restart". Level 3 adds rules 28, 33 and 45.
