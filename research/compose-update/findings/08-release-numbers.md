**Feasibility:** open

# How CI could number releases by itself

The user has [decided](../decisions.md) on a fixed version tag for each release, never moved, and asked: "Can we automate versions in CI/CD?" **Yes.** What the number is made of is open; this page compares and recommends. Code at `3fe72bbc`, sources accessed 2026-12-30.

## In short

- **Recommended: a counter, the workflow's own run number**, as `v2773`. GitHub hands it to the job, so nothing has to be looked up, kept or typed.
- **Each release gets a GitHub release of its own**, never replaced. That, not the number, is what makes CI simpler: the code that swaps the archive on the one release goes.
- **A weekly rebuild is a release like any other**, with the next number.
- **ghcr.io cannot lock a tag.** Our CI can refuse to overwrite one; whoever else may write the registry can. [A digest beside the tag](09-version-on-host.md#digest) closes that.

## The schemes

| | **Counter** (`v2773`) | Date and counter (`20261230.2773`) | Commit (`3fe72bbc…`) | A person's git tag (`v1.4.0`) |
|---|---|---|---|---|
| By itself | yes | yes | yes | **no** |
| What CI does for it | nothing: `github.run_number` ([gh-contexts]) | the date once for all jobs, about 2 lines | nothing; it tags so today (CI-32) | runs on the tag's push as well, which it does not do today; the person picks the number |
| The weekly rebuild | the next number | the next | **the same commit again**: needs a suffix, as `<commit>-<yyyymmdd>` today (CI-47) | needs a person each week, or a second scheme |
| Tells which is newer | yes | yes, and how old it is | no | yes |
| Says what changed | no | no | which code | yes, if kept with care |
| Can a number come twice | a re-run of a run keeps its number, so CI looks first (below). The count starts anew if the workflow's file is replaced by another | the same, without the last | the weekly one, without a suffix | if a person moves it |

**The counter has gaps**: every push on any branch counts, so releases go from 2636 to 2681. Harmless. A counter without gaps would have to be looked up, and a push and a weekly build at the same time could take the same one.

**Why not the date too?** It costs two lines and tells the age at a glance. A fair choice if the user wants to see that; the GitHub release shows the date anyway.

## What CI would do (inference, for the counter)

```mermaid
flowchart LR
  push["push to main, or weekly"] --> img["four jobs `images`: build what changed, as today"]
  img --> tag["each tags its image v2773, unchanged ones too"]
  tag --> all{"all four succeeded, and still the branch's head?"}
  all -- yes --> rel["a new GitHub release v2773 with the archive"]
  all -- no --> none["no release; the number stays unused"]
```

1. **`main` stays, as CI's own memory** of the last image, so that finding out what changed (CI-41, CI-42) stays as it is. No host goes by it any more.
2. **Each of the four jobs ends by tagging**, also where it built nothing: `docker buildx imagetools create --prefer-index=false -t …:v2773 …:main`. It fetches no layer, and the digest stays the same ([F1](../experiments/fixed-tags.md#f1)); without the flag the image gets a wrapper and another digest ([bx-create]). It skips a tag that is there.
   These jobs may write packages already, so **no job needs a new permission** (CI-38, CI-51).
3. **The weekly job pushes also where the inputs differ from `main`'s**, not only where a package is newer. [Why](#weekly).
4. **The job `archive` runs only if all four succeeded.** Each tag is then of this commit's inputs. It puts the version into the archive, looks that each image can be fetched without a login (CI-50), and makes the release: `gh release create v2773 claude-sandbox.tar.gz --latest`. `gh` uploads into a draft and publishes last ([gh-create]), so a run that is cut short leaves nothing that anybody can download.

<a id="weekly"></a>
**Success of the four jobs is not enough today.** **Fact** (`push` and `nothing_newer` in `.github/images.py`): the weekly job ends successfully and leaves `main` where it is if no Debian, Alpine or Python package is newer. It does not compare the inputs (CI-40). So:

1. A push changes the services' code and the host's part; the image's job fails, and `main` stays on the older image (CI-35).
2. The weekly build runs before a push has repaired it. No package is newer, so it succeeds and leaves `main` there.
3. All four are green, and the release would have **the older image beside the newer compose file**: the failure of [lab/050](../../../lab/050-main-tag/README.md) (f), which looks like a success.

Today `images.py unpushed` stops that: it compares the inputs, and no archive is made (CI-56). Two ways to keep the safety:

| | Lines | In the case above |
|---|---|---|
| **The weekly job leaves `main` alone only if the inputs are the same too** (recommended): `if weekly and nothing_newer(registry) and not changed(name)`, with the `changed` that is there | `unpushed` goes but for `changed`: −14 and +1 | the image that it has built anyway is pushed: the gap is **repaired** |
| `unpushed` stays as it is | 0 | no release until a push repairs it |

`changed` counts an image whose label cannot be read as changed, so that case is pushed too. **Inference** from the code; nobody has run it (ASM-98).

**Two traps, both from the documentation:**

- **No `--target`.** For a commit whose workflow files differ from the default branch's, GitHub asks for a permission that `GITHUB_TOKEN` cannot have ([gh-releases]). Without it the tag is on the branch's newest commit. The job looks at the head just before, so the two differ only if a push falls in between.
- **`--latest` said outright.** Left to itself GitHub sorts by the date of the commit ([gh-releases]), which a weekly rebuild shares with the release before.

A tag made with `GITHUB_TOKEN` starts no further run ([gh-token]).

## Can a tag be kept from being overwritten?

| | |
|---|---|
| **An image's tag at ghcr.io** | **No.** The registry's documentation has no such setting, and the request for it is open, without an answer from GitHub ([ghcr-immutable]). Our CI looks first and leaves a tag that is there |
| **The GitHub release, its archive and its git tag** | **Yes**, by the repository's setting "Enable release immutability", for releases made from then on ([gh-immutable]). The owner sets it, once. It cannot be used today, since the archive is replaced in place |
| **What the host runs** | A tag that is overwritten later does not reach a host that has it: a plain `up -d` does not ask again ([F3](../experiments/fixed-tags.md#f3)). A host that fetches it for the first time gets the new content, unless the file names the digest too |

## How many pile up

**Fact**, from CI's logs: of the 8 pushes to `main` from 2026-12-28 23:00 to 2026-12-30, 5 changed the archive and 3 changed nothing in it. No weekly build has run yet.

- Without a look at what changed, **every push to `main` is a release**: 8 in those two days. With one it had been 5. The look costs about 15 lines, and a needless release harms nobody, since each host updates when its user says so. **Recommended: leave it out.**
- **Weekly:** up to 52 a year; none where no image has a newer package only if that look is kept.
- **Room:** an unchanged image is one more name for the same layers. Storage at ghcr.io is free at present ([gh-billing]); each archive is 0.4 MB.
- **Nothing needs to be deleted**, and an old release can then be [gone back to](09-version-on-host.md#back).

## What goes of today's CI

Lines at `3fe72bbc`, counted; what comes is an estimate.

| | Lines |
|---|---|
| Goes: the swap of the archive on the one release, with its two names, renames, drafts and the comparison with the one there (`publish`, 48; `held`, 7) | −55 |
| Goes: the digests' list (`digests` in `archive.py`; `images.json`) | −20 |
| Goes: `images.py unpushed` and what it alone needs, about, but for its comparison `changed` | −14 |
| Comes: [that comparison in the weekly job](#weekly), without which this must not go | +1 |
| Comes: the tag for each image | +7 |
| Comes: the look that all four can be fetched without a login | +8 |
| Comes: the release | +6 |
| **Together** | **about −67** |

Its tests change too (`.github/tests/acceptance/test_ci_archive.py`, 416 lines): those of the swap go, some for the tags come. Not counted.

**Two behaviours change:** the weekly build also repairs an image that a push had failed to renew (CI-47). And where one image's weekly build fails, there is no release that week. Today the archive then takes the others' new digests (CI-48, CI-56).

## Assumption

| ID | In short |
|---|---|
| ASM-96 | our CI makes such a release at GitHub, with `GITHUB_TOKEN` alone, and a second attempt changes nothing: `untested` |
| ASM-98 | after a push whose image failed, the weekly build makes no release with the older image: `untested` |

**Confidence:** high for the numbers, `imagetools` (tried) and the documentation; medium for the whole job, which nobody has run, and for the lines.
