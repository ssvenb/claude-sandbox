**Feasibility:** open

# Where the version lives on the host, and how an update goes

Follows from the user's [decision](../decisions.md): a fixed tag for each release, "the images update with the compose file". How the host gets there is open; this page compares and recommends. What is tried is in [fixed-tags.md](../experiments/fixed-tags.md); the rest is **inference** from the code at `3fe72bbc` and the PoCs.

## In short

- **Recommended: (i), the compose file names the tag.** `install-host.sh` writes it from the archive, whose version it is. File, images and broker then come from one release, so **images that do not fit the file cannot arrive**, and the host needs no check. **That rests on CI**: it must release no image of older inputs, which takes [one comparison in the weekly build](08-release-numbers.md#weekly) (ASM-98).
- **The user need not know the version**: the address of the newest archive is always the same.
- **Every update makes all 12 containers anew**, not only those whose image changed. Compose goes by the image's name too, and the tag is part of it ([F2](../experiments/fixed-tags.md#f2)). That each exchange leaves an open run alone is shown image by image, not for all at once (ASM-94).
- **One thing to decide beside it:** [the digest behind the tag](#digest), about 15 lines, which gives the registry's writer nothing again.

## The forms

| | **(i) The file names the tag** | (ii) `${VERSION}` in the file, its value in `.env` | (iii) As (i), and install-host.sh ends with the command | (iv) As (ii), the file's own number in the tag |
|---|---|---|---|---|
| **An update** | archive, `install-host.sh`, the command | one command with the version in it | archive, `install-host.sh` | as (ii); after a change of the file as (i) |
| **To know beforehand** | nothing | the newest version, and whether it needs a newer file | nothing | the newest version for one's own file |
| **Images that do not fit the file** | **cannot arrive**, by CI's comparison | **can**: exit 0, `Started`, services restart in a loop ([lab/050](../../../lab/050-main-tag/README.md), (f)) | cannot arrive | not fetched: exit 1, nothing touched ([F6](../experiments/fixed-tags.md#f6)), but the message says only `not found` |
| **What tells of it** | not needed on the host | a check in the images (18 lines), in the journal alone | not needed | the failed fetch |
| **A broker older than the images** | cannot be: install-host.sh installs it | can be, untested | cannot be | can be, unless each change of the broker counts the number up |
| **Images update with the compose file** | **yes** | no | yes | no |
| **Logic that comes** | the version into the file | `.env`'s line and who writes it, the check, a second form of the names for a clone | (i), and about 3 lines | (ii) without the check, 2 lines in CI |

(v) **The version on the command line alone** is out: nothing on the host remembers it, and the next command brings the one of before back, or stops ([F5](../experiments/fixed-tags.md#f5)). (vi) A program that looks up the newest version and fetches it is more logic for what the fixed address gives already.

**(ii) does not fit the decision's own words**: there the images update apart from the compose file. It is here since it was asked for.

## The commands

**(i), recommended:**

```bash
curl -fL https://github.com/ssvenb/claude-sandbox/releases/latest/download/claude-sandbox.tar.gz | tar -xz
sudo ./claude-sandbox-v2774/install-host.sh --user "$USER"
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
```

- **No `--pull always`**: a tag that the machine does not have is fetched, one that it has is not asked for again ([F2, F3](../experiments/fixed-tags.md#f2)).
- The folder's name has the version, which `tar` can show; the web UI's General has a line for that today (`NEWEST`).
- `releases/latest/download/<file>` is GitHub's own fixed address ([gh-latest]).
- **`run.sh` stays the old folder's** until `./install.sh` is run in the new one, as today (SVC-49).

**(iii):** the first two lines. `install-host.sh` has the command in it already, for Docker's restart ([03](03-boot-and-restart.md)). It must leave it out where the stack has no options yet, at a first installation (STK-27).

**(ii):**

```bash
sudo sed -i 's/^VERSION=.*/VERSION=v2774/' /etc/claude-sandbox/.env && sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
```

## What else touches the images

| | (i) | (ii) |
|---|---|---|
| **`install.sh` with a changed option** | hands over no images. The broker brings up the file on disk, so its tag. **An older archive's `install.sh` brings no older image back** (ASM-95) | the same, by the version in `.env` |
| **The runs' image** | the broker takes the `jobs` container's image, 2 lines, as [lab/050](../../../lab/050-main-tag/README.md) (e) ran it | the same |
| **A clone** | its archive has no version, so the file has the bare names of the images built there, fetched from nowhere. The update stays `git pull` and `./install.sh`, with `install-host.sh` where the file changed (STK-09) (ASM-97) | the names need a second form without registry and version |
| **A boot, Docker's restart** | the containers that are there come back; nothing is fetched | the same |
| **The registry away, or a release not there** | exit 1, naming the image, no container touched ([F6](../experiments/fixed-tags.md#f6), and lab/050 (d)) | the same |
| **Cut short after `install-host.sh`** | new broker and file, old containers, until the command is run. So it is today between the two installers | – |
| **Old images** | **keep their names**, so `docker image prune` leaves them, unlike with a moving tag. `sudo docker image prune -a --filter label=claude-sandbox.host-image` removes those that no container uses ([F4](../experiments/fixed-tags.md#f4)) | the same |

<a id="back"></a>
**Going back** becomes possible: an older release's archive, its `install-host.sh`, the command. File, images and broker go back together. Untested, and nothing says that older services can read what newer ones have stored.

<a id="digest"></a>
## What the registry's writer gets

| | At an update | Between updates |
|---|---|---|
| **Today**, digests | nothing | nothing |
| The tag `main` (decided before, now replaced) | the sandbox and its secrets | nothing: Docker fetches at no restart |
| **A fixed tag** | **the same**: whoever may write the registry can overwrite `v2774` before a host has fetched it ([no lock](08-release-numbers.md)) | nothing, also where the command is run again ([F3](../experiments/fixed-tags.md#f3)) |
| **A fixed tag and its digest**, `…:v2774@sha256:…` | **nothing**: Docker goes by the digest, the tag is for the reader ([F7](../experiments/fixed-tags.md#f7)) | nothing |

The user has accepted that price (decision 2), when it bought the one command with the newest images. **With (i) it buys nothing any more**: the archive comes along at every update and can carry the digests, as today. It costs about 15 lines: CI's list of digests stays, and the file gets each behind its tag.
**We recommend it**, for the user to decide: it makes "never moved" true for the host, which ghcr.io cannot. The form with the least logic is without it.

**Who writes GitHub releases** becomes root on the host when `install-host.sh` runs, as today. With immutable releases, no longer by changing one that is out.

## All containers made anew: how bad?

- **Fact:** Compose compares a hash of the service's definition, and the image's name is in it ([compose-hash]). Tried: the same image under a new tag was made anew ([F2](../experiments/fixed-tags.md#f2)). With `main`, and with digests, only a changed image's containers were.
- **What it costs:** the seven services, `jobs`, the drivers and the web server end and start at each update, 3 to 14 s for each image in lab/050. Open runs' containers are not Compose's and go on.
- **It makes the fault of [`docker-init`](../decisions.md#docker-init) likelier to be met**, if it comes with each start.
- **To avoid it** the file would name each image by the release in which *it* last changed, or by digest alone. Either needs a list for each image again, and "one tag for each release" would no longer be what the file says. **Not recommended.**

<a id="learning"></a>
## How somebody learns of a new version

Not designed yet. Least first:

| | Lines | |
|---|---|---|
| **Nothing.** GitHub's page of releases; "Watch, Releases only" sends a mail | 0 | **recommended to begin with** |
| General in the web UI shows the version that runs, beside the commands it shows today | about 3 | useful with a report of a fault |
| The web UI asks GitHub for the newest and says so | more: a request to the internet, its failure, a wait | later, if missed |

<a id="balance"></a>
## The balance

Lines at `3fe72bbc`; what goes is counted, what comes estimated. It starts from [lab/050's](../../../lab/050-main-tag/README.md#what-it-needs-in-the-product).

| | `main` (lab/050) | **(i), fixed tags** |
|---|---|---|
| Mounts from disk, the unit gone, the file by `install-host.sh` | −150 | −150 |
| `install.sh` and the broker hand on no digests | −23 | −23 |
| CI's list of digests | −20 | in the next line |
| CI: a release of its own each time ([counted](08-release-numbers.md#what-goes-of-todays-ci)) | – | −67 |
| The loop for a late address, the sysctl | −15 | −15 |
| The names with registry and tag; a clone told apart, here by the missing version | +8 | +8 |
| The web server last | +4 | +4 |
| The commands in the web UI's General | −2 | +1 |
| **Together** | **about −200** | **about −240** |
| With a check for images that do not fit | about −180 | not needed on the host; CI's comparison is counted above |
| With the digest behind each tag | – | about −225 |

- **Most of the 40 lines more come from CI**, from no longer replacing one archive in place. A part of that could be had with `main` too.
- **What goes:** the staging, the unit, the list of digests, the swap of the archive, `unpushed` but for its comparison, the loop. **What comes:** a version in the archive, a tag for each image, the comparison in the weekly build, the web server's dependency.
- **Not counted:** CI's tests, and `install.sh`'s removal of old images (10 lines), which can go in either form if the command above is enough (STK-13).
- (iii) is 3 lines more. (ii) with its check is about 25 lines more than (i), by our estimate. (iv) about 10 more.
- Once, then deleted: the migration script, about 100.

<a id="carries-over"></a>
## What the PoCs show for it

| | Carries over | Does not |
|---|---|---|
| [040 to 049](../decisions.md#carries-over) | mounts, boot, units, Docker's restart, as before | that only a changed image's containers are made anew (044) |
| [050](../../../lab/050-main-tag/README.md) (a) | an open run goes on through the exchange of each image | **"only the changed image's containers"**; all four at once was not run |
| 050 (b) | nothing new, nothing changes ([F2](../experiments/fixed-tags.md#f2) too) | |
| 050 (c), (d) | all: Docker's part, not the tag's | |
| 050 (e) | the three lines in `install.sh`, the broker's two; that it works without the stack's unit | the sign by which a clone is known: here the missing version |
| 050 (f) | **why (ii) needs a check**, and what an unfit image does | for (i) the case is gone |
| 050, ghcr.io | fetching without a login | making the tags there (ASM-96) |
| [051](../../../lab/051-web-server-last/README.md) | all. Every update now makes the web server anew, so **an update without its address leaves the web UI down each time**, not only where its image changed | |

## Assumptions for a small PoC

| ID | In short |
|---|---|
| ASM-94 | the update of (i) with an open run: all anew at once, the run goes on, a boot in between does no harm |
| ASM-95 | after it, `install.sh`, an older archive's too, and a new run bring no older image back |
| ASM-97 | a clone's file fetches nothing and its update works |

One stand-in host of `lab/level2` does for ASM-94 and 95. [ASM-96](08-release-numbers.md) needs a repository at GitHub that may be written to; ASM-98 does with the registry and the stand-in for `gh` that CI's own tests have. No unit, timer or drop-in is needed for any of it.

**Confidence:** high for what Compose does (tried); medium to high that (i) lets no unfit image in, which rests on CI's comparison (ASM-98); medium for the lines.
