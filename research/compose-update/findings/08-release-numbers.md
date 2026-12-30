**Feasibility:** open

# How CI sets the versions, and which tags it publishes

The user has [decided](../decisions.md) on versions `<major>.<minor>.<bugfix>`, and on what sets each part. It takes the place of the workflow's run number, which this page recommended before. **Decided since:** the two tags below, the file naming the moving one, the first release `0.1.0`. How CI's program does it is this page's proposal. Code at `3fe72bbc`, sources accessed 2026-12-30.

## In short

- **Two tags for each image (decided).** `1.4.2`, which stays, and `1.4`, which CI moves to the newest bugfix. The compose file names `1.4`.
- **CI works the version out** from the last GitHub release and the files changed since. Nobody keeps a number but the major's, one line in a file.
- **A minor is a change below one short list of paths** ([10](10-interfaces.md)). Everything else is a bugfix; where nothing that anybody installs has changed there is no release.
- **CI gets about 10 to 15 lines shorter**, not 45 as this page had estimated, by a release of its own each time in place of one archive that is swapped.

<a id="tags"></a>
## Which tags, and which the file names

| The file names | A bugfix reaches the host | A minor reaches it by accident | Verdict |
|---|---|---|---|
| **`1.4`, moved to each bugfix** | by a command, no new file | **no**: it is `1.5` | **decided**; the plain reading of the user's words |
| `1.4.2`, fixed | only with a new file, or by hand | no | goes against "needs no docker compose update" |
| `1`, or `main` | by a command | **yes**: new images on an older file, [lab/050](../../../lab/050-main-tag/README.md) (f) | what the user has given up |
| `1.4` and a digest | **not at all**: the digest wins ([F11](../experiments/fixed-tags.md#f11)) | no | [the conflict](09-version-on-host.md#digest) |

`1.4.2` is there to look something up, to pin a host, and to go back. **"Never moved" holds for it, not for `1.4`.**

**`1.4` stops for good once `1.5` is out.** A host that stays on it gets no security updates any more, and its command says that all is well. [How somebody learns of it](09-version-on-host.md#learning) therefore matters more than before.

<a id="how"></a>
## What CI would do

**Run as a prototype, with a stand-in for GitHub** ([lab/071](../../../lab/071-version-program/README.md)): over a made-up history of 37 steps, each of 2062 files alone, and 36 cuts, each version was the one expected, and no exact tag of a finished release was moved. What GitHub itself does (ASM-96) is **inference** from its documentation.

```mermaid
flowchart TD
  img["four jobs `images`, as today"] --> ok{"all four succeeded, and still the branch's head?"}
  ok -- no --> none["no release"]
  ok -- yes --> maj{"VERSION is ahead of the last release?"}
  maj -- yes --> M["2.0.0, or 1.5.0 by hand"]
  maj -- no --> min{"a listed path changed since the last release?"}
  min -- yes --> N["1.5.0"]
  min -- no --> bug{"an image differs from its tag 1.4, or the host's part changed?"}
  bug -- yes --> B["1.4.3"]
  bug -- no --> none
```

All of it in one job after the images, in place of today's `archive`:

1. **The last version** is the latest GitHub release's name (`gh release view`). No file and no counter in the repository holds it.
2. **What has changed** is `git diff --no-renames --name-only 1.4.2 HEAD`. **Without `--no-renames`** git names a moved file by its new place alone, and a contract moved out of the list would go out as a bugfix. **The archive is compared by what it holds at both commits**, not by the changed paths, or a deleted manifest is missed (both lab/071). So a release that failed is made good by the next one: its changes are still in the difference.
3. **`VERSION`**, a file of one line at the repository's root, says the least that the next release is to be. **It begins with `0.1`. Written to `1.0` by hand, in the pull request that is the refactoring, it makes the major.** The same file raises the minor by hand where the paths do not show it, and costs nothing more.
   A clone has this file too, so the archive's own version needs another name; the PoC's is `release` ([lab/069](../../../lab/069-install-from-clone/README.md)).
4. **The order:** the tags `1.4.3` on all four images, then the GitHub release with the archive, then the tag `1.4` on all four. Each tag is made in the registry alone, by `docker buildx imagetools create --prefer-index=false` ([F1](../experiments/fixed-tags.md#f1)).
   Cut short before the release, nothing counts and the number is used again. Cut short after it, the images differ from `1.4`, so the next run makes a bugfix that repairs it. **Seen in lab/071:** a minor cut short there leaves an archive whose tag `1.5` is not there until CI's next run, or until the failed job is run again.
5. **One at a time:** `concurrency` with a group of its own for this job, so that a push and a weekly build cannot take the same number ([gh-concurrency]).

**`main` stays as CI's own memory** of the last image (CI-41, CI-42). No host goes by it.

**What is new in permissions:** this one job writes the registry and the releases. CI-38 and CI-51 give each to a job of its own today, so both change. It builds nothing, and runs no code of a plugin, an agent or a test. The other way, each image's job moving its own tag, would move `1.4` for one image where another's job fails.

**`--target` with the commit, said outright.** The release's tag must be on this very commit: were it on a newer one, that push's changes would be missing in the next difference, and an interface change would go out as a bugfix. This corrects what this page said before. The price: if a push that changes a workflow file comes in between, GitHub refuses the release ([gh-releases]), the check fails, and that push's own run makes it.
**`--latest`** too, since a weekly rebuild shares its commit's date with the release before.

A tag made with `GITHUB_TOKEN` starts no further run ([gh-token]).

<a id="weekly"></a>
### The weekly rebuild

**It is a bugfix**: `1.4.3`, by rule "an image differs from its tag". Where no package is newer there is none.

**It must compare the inputs too.** **Fact** (`push` and `nothing_newer` in `.github/images.py`): the weekly job ends successfully and leaves `main` where it is if no Debian, Alpine or Python package is newer. It does not compare the inputs (CI-40). So:

1. A push changes the services' code and the host's part; the image's job fails, and `main` stays on the older image (CI-35).
2. The weekly build runs before a push has repaired it. No package is newer, so it succeeds and leaves `main` there.
3. All four are green, and the release would have **the older image beside the newer compose file**: lab/050 (f), which looks like a success.

Today `images.py unpushed` stops that (CI-56). **Recommended:** the weekly job leaves `main` alone only if the inputs are the same too, `if weekly and nothing_newer(registry) and not changed(name)`, with the `changed` that is there. The image that it has built anyway is then pushed, so the gap is repaired. `unpushed` goes but for `changed`. Keeping `unpushed` instead is 14 lines more.
**Shown** by [lab/072](../../../lab/072-weekly-older-inputs/README.md), with stand-ins for `docker` and `gh`: today's code leaves the older image under `main` with every job green; with the condition the weekly run pushes the image. Besides, the job `archive` starts today also where an image's job has failed; the release's has to ask for success. That line of the workflow was not tried.

## What it would have made of the last days

**Fact**, the rule run over the 8 pushes to `main` from 2026-12-28 23:00 to 2026-12-30:

| Push | Listed paths changed | Would be |
|---|---|---|
| `e11ef753` | 38, the whole stack | 0.1.0 |
| `6bd69b6b` | none; `src/orchestration/host/stack.py`, which `install.sh` runs | 0.1.1 |
| `d72fb39b` | none, `.github/` alone | no release |
| `fc560300` | `src/broker/sandbox_api.py` | **0.2.0** |
| `0935e14b` | the seven `contract.py`, **in a comment alone** | **0.3.0** |
| `3fe72bbc` | none; services, web driver and pages | 0.3.1 |
| `9a8da86f`, `5241e49c` | none | no release |

Two minors and two bugfixes in two days. **One of the minors was needless**: paths cannot tell a comment from a change. That costs an `install-host.sh` too many and breaks nothing. A small sample, of busy days.

## Can a tag be kept from being overwritten?

| | |
|---|---|
| **An image's tag at ghcr.io** | **No.** Its documentation has no such setting, and the request for it is open, without an answer from GitHub ([ghcr-immutable]). `1.4` could not be locked anyway |
| **The GitHub release, its archive and its git tag** | **Yes**, by the repository's setting "Enable release immutability", for releases made from then on ([gh-immutable]). The owner sets it, once |

**Piling up:** by the days above two releases a day while work goes on, and up to 52 a year besides. An unchanged image is one more name for the same layers, storage at ghcr.io is free at present ([gh-billing]), and an archive is 0.4 MB. Nothing needs to be deleted.

<a id="what-goes-of-todays-ci"></a>
## What goes of today's CI, and what comes

**By the prototype of lab/071 about −10 to −15 lines**: its 89 lines take the place of 93 in `archive.py` and most of `unpushed` (14), and the workflow gets about 5 more. The table is the estimate that this page made before, too good by about 30; it stays for what goes and comes. Lines at `3fe72bbc`.

| | Lines |
|---|---|
| Goes: the swap of the archive on the one release (`publish`, 48; `held`, 7) | −55 |
| Goes: the digests' list (`digests` in `archive.py`; `images.json`) | −20 |
| Goes: `images.py unpushed`, about, but for its comparison `changed` | −14 |
| Comes: [that comparison in the weekly job](#weekly), without which this must not go | +1 |
| Comes: the version: the last one, the difference, the list of paths, `VERSION` | +15 |
| Comes: each image compared with its tag `1.4`, asked without a login (CI-50) | +10 |
| Comes: the two tags | +8 |
| Comes: the release | +6 |
| Comes: in the workflow: one at a time, the whole history fetched, the permission | +4 |
| **Together, as estimated then** | about −45 |

With the run number the same estimate gave −67. Its tests change too (`.github/tests/acceptance/test_ci_archive.py`, 416 lines) and are not counted.

**Two behaviours change:** the weekly build also repairs an image that a push had failed to renew (CI-47). And where one image's weekly build fails, there is no release that week; today the archive takes the others' new digests (CI-48, CI-56).

<a id="major"></a>
## What a major is, mechanically

**The same as a minor: a new archive and `install-host.sh`.** The number says to people that they have to read first. Besides:

- **A migration script where one is needed**, at the repository's root, deleted once done (`CLAUDE.md`). New: it stays in the archives of the releases that had it, so a host that comes late takes that release first and then the newest.
- **`install-host.sh` refuses by what it finds on the machine**, not by comparing numbers. It did so for the broker of an earlier version until [pull request #594](https://github.com/ssvenb/claude-sandbox/pull/594) took that out with its migration (MIG-02). For this one it is [3 lines](../migration.md#what-lab068-showed), which go with the script.
- Nothing else. In particular CI does not judge what "changes the architecture": a person writes `VERSION`.

The change that this topic is about, with its migration, is the first release, **`0.1.0`** (decided). The rules are the same below `1.0.0`. The first major, `1.0.0`, comes when a person writes it.

## Assumptions

| ID | In short |
|---|---|
| ASM-96 | our CI makes such a release at GitHub, with `GITHUB_TOKEN` alone: `untested` |
| ASM-98 | after a push whose image failed, the weekly build makes no release with the older image: `doable` ([lab/072](../../../lab/072-weekly-older-inputs/README.md)), with stand-ins for `docker` and `gh` |
| ASM-101 | over a made-up history CI's program gives the right versions, and makes good what was cut short: `doable` ([lab/071](../../../lab/071-version-program/README.md)), with a stand-in for GitHub |

**Confidence:** high for the rule's result over the last days (run), for `imagetools` (tried) and the documentation; high for the program's versions (run); medium for the whole job at GitHub, which nobody has run, and for the lines.
