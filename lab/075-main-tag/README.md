---
tests: [ASM-81]
verdict: confirmed
---

# 075: the images by one moving tag, `main`, and `up -d --pull always`

## Assumption

> With the stack's file on disk naming its images by the moving tag that the user picks (`main`, or one for each template version), `sudo docker compose -f /etc/claude-sandbox/compose.yml up -d --pull always` after CI has moved one image's tag makes anew that image's containers alone, a running session going on; with no tag moved it makes none anew; and where the registry does not answer it changes nothing. Refuted if another container has a new ID, the session ends, or what ran is down.

Source: [ASM-81](../../research/assumptions.md), page
[research/compose-update/findings/02-mechanisms.md](../../research/compose-update/findings/02-mechanisms.md). The tag is `main` and the parts (a) to (f) below are the task's, of 2026-12-30.

## Hypothesis

`--pull always` moves the tag on the machine, and Compose compares each container's image by its ID, so a moved tag has the effect that another digest had in [044](../044-update-keeps-session/README.md). Docker itself never fetches at a restart. What fails is an image that needs more than the machine's compose file gives it, and the command does not say so.

## Criteria

- **(a)** confirmed: for each of the four images only its containers have new IDs, the run's containers keep ID and start, its output has every line once, a prompt is answered with those before it. **(b)** no container has another ID or start.
- **(c)** the same containers and images after a boot and after Docker's restart, and no request to the registry.
- **(d)** the command fails with a message that names the registry, no container is touched.
- **(e)** after a changed option and in a new run no container is of an older image than before.
- **(f)** has no yes or no for its first half: what happens is recorded. For its second half, confirmed: a check in the image gives one sentence that names `install-host.sh`, and the newer file with the command repairs the stack.
- Refuted: the opposite of any, or a unit besides the broker's two is needed.

## Timebox

Half a day for all parts.

## How to run

`./run.sh` (about 20 minutes, at most four stand-in hosts at a time), or `./run.sh PART...`. A part is a function of [run.py](run.py) with a log of its own in [results](results).
The experiment ran under the number 050, which its raw logs still have in the stand-in registry's names (`t050update`, `t050away`); [run.py](run.py) now makes `t075…`.
Versions and the host: [../level2](../level2/README.md); the tag and the file on disk: [tags.py](../level2/tags.py).

## Results

| Part | Verdict | Log |
|---|---|---|
| (a) a new release, one image at a time, a run open | **confirmed** | [update](results/update.log) |
| (b) nothing new | **confirmed** | [update](results/update.log) |
| (c) a boot, Docker's restart | **confirmed** | [boot](results/boot.log) |
| (d) the registry away | **confirmed** | [away](results/away.log) |
| (e) `install.sh` and the runs' image | **refuted for today's code, confirmed with three small changes** | [install](results/install.log), [update](results/update.log) |
| (f) new images on an older file: is the failure clear by itself? | **refuted** | [mount](results/mount.log), [env](results/env.log), [service](results/service.log) |
| (f) a check in the image makes it clear enough | **confirmed for the journal, refuted for the command's own output** | [guard](results/guard.log) |
| the real `ghcr.io/ssvenb/…:main`, no login | **confirmed** | [ghcr](results/ghcr.log) |

**(a), (b)** `services`: its seven containers; `drivers`: three; `runs`: `jobs`; `web-server`: one. 3 to 14 s each. With nothing new: exit 0 in about 1 s, nothing touched.

**(c)** With a newer image in the registry, the same 12 containers of the same images came back in 2 to 3 s, and the registry had not one request. The next command then brought the newer image.

**(d)** Refused: exit 1 after 1 s. Packets dropped: exit 1 after 16 s, `Get "https://registry.lab/v2/": context deadline exceeded`. One image of the four not to be had: exit 1, naming it, and no container is touched, the images that had moved included. The open run goes on each time.

**(e)** What decides it today:

- **`install.sh`**: `listed()` (`src/orchestration/host/stack.py`) hands over the archive's `images.json`, and `Stack.fetched` (`src/broker/stack.py`) puts each image's bare name on that digest. **Observed: the newest images there, `./install.sh --port 8788` brought the archive's older ones back.**
- With the tags in the file and `install.sh` as it is: `refused: the option images: 'claude-sandbox-services' is none of the stack's that a registry has ()`.
- With three lines changed (no list handed over; a clone told by a file that only a clone has, since the missing list says it today; `--pull missing` for `never`) a changed option made `web` and `web-server` anew, of the tag's images. A newer one in the registry was neither fetched nor in the way.
- **Units:** steps 1 and 2 ran with today's `claude-sandbox-stack.service`, by which step 1 also put the newer images into effect. **Before step 3 it was stopped, disabled and deleted**, and `install.sh` then did all of the above without it. The listing after it has the broker's two, and 18 mount units, which systemd makes of today's staging under `/run`; that staging goes on the decided path.
- **A run's containers**: the sandbox service asks for `claude-sandbox-runs`, and the broker looks up that bare name (`runs_image`), which nothing renews any more. With the 2 lines of [patch_product.py](../level2/patch_product.py) it takes the image of the `jobs` container: a new run had the updated image, not an older one, nor one that was in the registry only.

**(f)** The next release's images need something that the file on disk does not give. The change in the image is one line of the product's own code each; for the missing service the new images are the real ones.

| Missing | The command | 20 s later | What says so |
|---|---|---|---|
| **a mount** (the services' key in another file) | **exit 0, `Started`** | all seven services restart over and over | journal: `cannot start: …/service-2.key is missing: run ./install.sh to write it`, **the wrong advice** |
| **a variable** (the services' addresses) | **exit 0, `Started`** | `jobs` alone not healthy | journal: `the sandbox service does not answer at 127.0.0.1:17810`, which leads nowhere |
| **a service** (`poll`) | **exit 0, `Started`** | `jobs`, `web`, `orchestrator` not healthy | **the journal's last line looks as always**, the web UI's API answers |

- **What the user sees:** the command looks like a success. `docker compose ps` shows it. The web UI's pages load (200). With the services down its API gives no answer in 20 s; with `jobs` down, a 500 that names `jobs`.
- **The old state does not come back by itself**, neither in 3 minutes nor by a boot. The old images are still there, but without a name.
- **An open run's containers go on**, its output complete once the stack is repaired.
- **The way out worked in the recorded runs, but see the fault below:** the newer file on disk (here written by the lab, as `install-host.sh` would) and the command.

**The least logic.** The compose file hands the services its version, and a service whose image needs a higher one ends with one sentence:

> cannot start: this image needs /etc/claude-sandbox/compose.yml of version 12, and this machine's is older (none): run install-host.sh of the newest archive, then the update's command again

It is in the journal and in `docker compose logs`. **The command itself still ends with 0 and `Started`.** Two ways to have the command say it were tried:

| | The command | Price |
|---|---|---|
| `--wait` added to it | exit 1 after 1 to 3 s, `container claude-sandbox-…-1 is unhealthy` | another command than the one decided, and **a false alarm at the repair**: exit 1 since `jobs` still counted as unhealthy, all healthy without another change some seconds later ([guard_wait](results/guard_wait.log)) |
| the web server's container waits for `service_healthy` in place of `service_started` | exit 1, `dependency failed to start: container claude-sandbox-sandbox-1 is unhealthy` | **not to be used: the repair can block itself.** Some minutes later the web driver is unhealthy, since the services are away; the web server waits for it, and that error cancels the start of the services: exit 1, the sandbox service `created`, the same the second time ([waits](results/waits.log)). With `required: false` beside it the command ends with 0 again ([waits_optional](results/waits_optional.log)) |

**A fault seen beside it, not explained.** Twice one container was not started: `error mounting "/usr/local/bin/docker-init" to rootfs at "/sbin/docker-init": … openat docker-init: no such file or directory`, exit 1. Each time it was `agent`, once at a repair and once at a first start, while other containers of the same image started.

- **Cause: not known.** The first start rules out that a *moved* tag or an older file is needed for it, and no more. Both hosts named their images by the tag and used `--pull always`; no host without these was run beside them. Nested sandbox or Docker: not known either.
- **Whether a second command helps: `untested`.** The recorded attempt ([fault-docker-init.txt](results/fault-docker-init.txt)) does not decide it: it was made on the host of `waits`, whose `service_healthy` ended the command for another reason (`jobs` unhealthy) before `agent` had its turn. The other case was with `service_started`, but its log was overwritten by the next run, so nothing is claimed from it.
- **The remedy: `untested`.** After `docker rm -f` of the container the same `service_healthy` stopped the command, and `agent` stayed `Created`.
- **How often:** in 88 exchanges of the seven services' containers in a row none failed ([repeated](results/repeated.log), [control](results/control.log), and both `-alone`), so it could not be brought about to record the rest. One more repair, in `guard`'s first run, failed without its message being kept.

To decide it: the loops `repeated` and `control` on a real machine, and at the first failure the command again, then `docker rm -f` of that container and the command.

## Verdict

**ASM-81: confirmed**, for the tag `main`: (a), (b), (c), (d). It holds against ghcr.io too, for the first start and with nothing new. (e) needs the three small changes. (f): the update is only as safe as the compose file is new, and nothing says so by itself.

## Limits

- A stand-in host ([../level2](../level2/README.md)), not a real machine.
- **Untested: a moved tag at ghcr.io itself**, since this run may not publish there. It would need a push to `main` that changes an image, and the command before and after it.
- **Untested: (f) with a broker that is older than the images.** `install-host.sh` installs the broker too, so new images can ask an old broker for something it does not know. It would need a release that changes both.
- (e) ran with today's mounts under `/run` and today's `stack.py up` (its step 3 without the stack's unit), since the decided installer is not written. The command's first half was `docker compose pull` there. A clone was not run.
- In (f) the newer file was put there by the lab. `install-host.sh` itself was not run between.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate. **The decided path against today:**

| | Lines |
|---|---|
| [The earlier balance](../level2/README.md#net-balance-of-level-2-as-tested) of "mounts from disk, the file written by `install-host.sh`", with digests: host −200, tests +50 | **−150** |
| Goes: `images.json` and all that hands digests on: `listed` and its use (10), the check of the option `images` (5), `of_the_registry`, the registry's line and what reads them (8) | −23 |
| Goes: `digests()` in `.github/archive.py`, and its place in the archive (20) | −20 |
| Goes: the broker's loop, `follow_stack` and its thread (12); the sysctl's file, counted as coming (3) | −15 |
| Goes: the three commands that fetch an archive in the web UI's General (`NEWEST`), for the one command | −2 |
| Comes: each image's name with registry and tag for an archive, its bare name for a clone; a clone told by another sign | +8 |
| Comes: the web server last ([076](../076-web-server-last/README.md)) | +4 |
| **The decided path, nothing done about (f)** | **about −200** |
| With the check in the image: the version in the file (2), the comparison in `Service.main` (6), a test that the two numbers agree (10) | +18 |
| **The decided path with that check** | **about −180** |

CI needs nothing new: it moves `main` today. The migration script, about 100 lines, comes once and is deleted.

## For the user's decision: (f)

| | Lines | What it gives |
|---|---|---|
| **1. Do without.** The release notes say when `install-host.sh` is needed | 0 | Tenable only where whoever updates reads them first. The one command fetches no notes, and a miss looks like a success |
| **2. The check in the image** | about 18 | one right sentence in the journal, in place of a wrong one. **It also makes a small failure a whole one:** no service starts, where a missing variable alone had left the rest running. The number is to be raised only where an image cannot do without the new file |
| **3. The same, and `--wait` at the end of the command** | 18, and the command's text | the command itself fails and names a container, but does so once at the repair too, when all is well |
| **4. The same, and a second command to look:** `sudo docker compose -f /etc/claude-sandbox/compose.yml ps`, half a minute later | 18, and a line in the README | `Restarting`, then the journal has the sentence |

**Recommended (inference): 2 with 4.** 1 is tenable while one person runs the machine and makes the releases; for anybody else it is not, since the only hint is wrong. How often it matters: the template went from version 1 to 11 in the four days of its making, and has not changed since it reached `main` on 2026-12-29.
