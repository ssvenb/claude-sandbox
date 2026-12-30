**Feasibility:** doable

# The version on the host, and how each kind of update goes

[Decided](../decisions.md): the compose file that `install-host.sh` writes from a release's archive names the version; `install-host.sh` runs `docker compose up -d` itself at its end; versions are `<major>.<minor>.<bugfix>`, and a bugfix needs no new compose file. **Since then also decided:** the file names `X.Y` without a digest, `pull_policy: always`, and `docker compose up -d` is automatic enough. How that fits together is worked out here. What is tried is in [fixed-tags.md](../experiments/fixed-tags.md); what [lab/065 to 069](../options.md#assumptions) ran on the real stack is named; the rest is **inference** from the code at `3fe72bbc` and the PoCs.

## In short

- **The file names `1.4`, with `pull_policy: always` (decided).** Then the plain `docker compose up -d` is the bugfix update, and `install-host.sh` ends with the same command.
- **"Automatically" goes as far as that command.** Nothing fetches in the background, and **restarting is not enough**: neither a boot, nor Docker's restart, nor `docker compose restart` fetches or exchanges anything.
- **A bugfix makes anew only the containers whose image changed** ([lab/065](../../../lab/065-bugfix-update/README.md): 2 to 8 s). **A minor makes all 12 anew** ([lab/066](../../../lab/066-minor-update/README.md)): the web UI's pages are away for about 11 s, its API for 13, the sandbox service for about 5. An open run goes on in both.
- **`install-host.sh` rewrites the options before it brings the stack up**, into [one merged file](#one-file) (decided).
- **No digest beside `1.4` (decided):** with one, no bugfix ever arrives.
- **Somebody has to learn of a minor**, since `1.4` gets no more fixes from then on, and the command does not say so.

<a id="commands"></a>
## The commands

**A bugfix** (`1.4.2` to `1.4.3`):

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
```

**A minor or a major** (to `1.5.0`, `2.0.0`):

```bash
curl -fL https://github.com/ssvenb/claude-sandbox/releases/latest/download/claude-sandbox.tar.gz | tar -xz
sudo ./claude-sandbox-1.5.0/install-host.sh --user "$USER"     # ends with the command above
cd claude-sandbox-1.5.0 && ./install.sh                        # with the flags as before: for run.sh alone
```

- **A major** has its migration script before `install-host.sh`, where it has one; `install-host.sh` refuses without it ([major](08-release-numbers.md#major)).
- **Why `./install.sh` too:** `claude-sandbox`, the command, is a link to the folder that `install.sh` last ran in. A minor may have changed what `run.sh` and the services say to each other; an older `run.sh` then stops with the op's name (SVC-49). Whoever uses the web UI alone can leave it out. It is so today. The web UI's General shows the flags.
- **Nobody has to know a version**: the address is always the newest release's ([gh-latest]). The folder's name has it.
- **To run the newest archive's `install-host.sh` always works**, for a bugfix too: the file stays as it is, and its last command fetches.
- **At a first installation** `install-host.sh` leaves its last command out, since the stack has no options yet (STK-27); `./install.sh` brings it up, as today. The sign is that `options.json` is not there ([lab/066](../../../lab/066-minor-update/README.md)).
- **Where that command fails**, `install-host.sh`'s message has a sentence on [the `docker-init` fault](../decisions.md#docker-init): remove the container that does not start, then the command again (decided).
- **Where the web UI's address is not there**, that command ends with 1, all else up. `install-host.sh` should then end with a warning, not as failed.

<a id="one-file"></a>
## One file, with the options in it

**Fact** (lab/066): `install.sh`'s options (the port, `--skip`, the sign-in) and the digests of root's files are part of what Compose is given. A new file without them would bring the stack up without them. So `install-host.sh` calls root's program first, which reads the kept `options.json` and writes them anew; then it runs the command.

| | Files in `/etc/claude-sandbox` |
|---|---|
| As lab/065 to 070 ran it | four: `compose.yml` (an `include` of the next two), `stack.yml`, `options.yml`, `.env` |
| **Decided** | **one, `compose.yml`, merged, the options in it** |

**Not run in a PoC.** What the PoC noted of it ([level2](../../../lab/level2/README.md#balance-of-the-decided-form)): root's program could write it by `docker compose config`; about the same number of lines; the file is then no longer the template's text, and `install-host.sh` **still has to keep the template beside it**, since a changed option is merged anew. Where that lies is for whoever builds it.
**To try while building** (inference): that `--skip` leaves nothing in the web server's `depends_on` of a container that is not there ([lab/051](../../../lab/051-web-server-last/README.md)); that `pull_policy` and the tag `X.Y` come through the merging unchanged; that a changed option makes only its own containers anew.

<a id="automatic"></a>
## "Fetched automatically": what that can mean

| | Fetches the newest bugfix? | |
|---|---|---|
| `up -d --pull always` | yes | lab/050 (a). To be remembered |
| **`up -d`, with `pull_policy: always` in the file** | **yes** ([F9](../experiments/fixed-tags.md#f9)) | **decided**. No line more: the template has `pull_policy: never` today |
| `up -d` without either | **no**: the machine has a `1.4` ([F8](../experiments/fixed-tags.md#f8)) | |
| `install-host.sh` | yes, by its last command | |
| `docker compose restart`, `docker restart`, `systemctl restart docker`, a boot | **no** ([F8](../experiments/fixed-tags.md#f8), lab/050 (c)) | they start the containers there are. **"Just by restarting the docker stack" does not do it** |
| By itself, in the background | **not possible within what is decided** | a timer or a unit is ruled out; a container that does it needs Docker's socket, which no container may have (STK-14; SEC-111 for the broker's). **Not proposed** |

**The price of `pull_policy: always`:** the command needs the registry each time. Without it a plain `up -d` ends with 1, also where nothing is new; what runs is not touched ([F10](../experiments/fixed-tags.md#f10)). For a repair without the registry, `--pull missing` goes before the file's word ([F10](../experiments/fixed-tags.md#f10)).

- **`install.sh` with a changed option** should ask for `--pull missing`: a change of the port is no update, and needs no registry.
- **The sign-in's image** has its digest and another registry (quay.io). It keeps `missing`, so that this one's absence does not stop an update.
- **A clone** keeps `never`.
- Compose leaves `pull_policy` out of what it compares ([compose-hash]), so the word itself makes no container anew.

## What else touches the images

| | |
|---|---|
| **`install.sh`** | hands over no images. The broker brings up the file on disk. **An older archive's `install.sh` brings no older image back**, and fetches nothing ([lab/067](../../../lab/067-no-older-image/README.md)). Its check of the template's version (STK-09) stays for a clone only (decided): in an older archive it would advise to run the older `install-host.sh`, which brings the older minor back |
| **The runs' image** | the broker takes the `jobs` container's, 2 lines (lab/050 (e)). A new run then has the bugfix that the stack has, not one that is only in the registry |
| **A clone** | has no version, so its file has the bare names of the images built there. Its update stays `git pull` and `./install.sh`, with `install-host.sh` where the file changed (STK-09). The sign is that the archive's file with the version, `release` in the PoC, is not there ([lab/069](../../../lab/069-install-from-clone/README.md)) |
| **The registry away, or a tag not there** | exit 1, naming the image, no container touched ([F6](../experiments/fixed-tags.md#f6), lab/050 (d)) |
| **Old images** | they stay until somebody runs `docker image prune` (taken as a default). **The plain command removes a bugfix's**, which have lost the name `1.4` to the newer image. **It leaves a minor's**, which keep theirs: for these it takes `sudo docker image prune -a --filter label=claude-sandbox.host-image` ([F4](../experiments/fixed-tags.md#f4)) |

<a id="back"></a>
**Going back.** To an older minor: its archive and `install-host.sh`, which brings that minor's newest bugfix. The first was run between two releases of the same code ([lab/066](../../../lab/066-minor-update/README.md)). To an older bugfix: [pin it](#pin), untested on the stack. Nothing says that older services can read what newer ones have stored.

<a id="mismatch"></a>
## Can images meet a file that does not fit?

**Not by a minor:** its images have another tag, which only a new file names. **By a bugfix only if CI took a change for one that was none.** What keeps that away is [the list of paths](10-interfaces.md#risk), and that CI releases no image of older inputs ([ASM-98](08-release-numbers.md#weekly)).

<a id="digest"></a>
## The digest: given up

**Decided: A.** The user accepts that whoever can write to the registry gets the sandbox and its secrets at the next update, not the host. A host can still be pinned by hand.

The user had said yes to "tag and digest" **before** giving the scheme with bugfix releases. The two do not go together: beside a digest Docker does not look at the tag, so `1.4@sha256:…` stays what it was when the file was written ([F11](../experiments/fixed-tags.md#f11)).

| | A bugfix arrives by the command | Who may write the registry, and nothing else, gets | Lines |
|---|---|---|---|
| **A. `1.4`, no digest (decided)** | yes | at the next `up -d` **the sandbox and its secrets, not the host** | 0 |
| **B. `1.4.2` with digests** | **no**: every bugfix is a new archive and `install-host.sh` | nothing | about +15 |
| **C. A, and whoever wants to pins by hand** | yes, until pinned | as A; once pinned, nothing | 0, and a paragraph in the README |

**C is there anyway.** The bugfix that arrives by one command is what the scheme is for, above all for security updates, and it has the price that the user had accepted before, for the tag `main`. It is dearer than today, where the registry's writer gets nothing. Who that is: CI on `main`, and the repository's owner.

<a id="pin"></a>
**To pin** ([F12](../experiments/fixed-tags.md#f12)): a file of root's beside the first, with each image's exact version and digest, named at each command:

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml -f /etc/claude-sandbox/pin.yml up -d
```

It holds only for commands that name it. `install-host.sh` and `install.sh` do not, and would bring `1.4` back. Good for holding a host for some days, not for good.

**Who writes the repository's contents** becomes root on the host at the next minor, as today when `install-host.sh` runs. A bugfix does not run it.

<a id="learning"></a>
## How somebody learns of a new version

A bugfix needs no news: the command brings it. **A minor does**: until somebody installs it, the host gets no security updates, and `up -d` ends as if all were well.

| | Lines | |
|---|---|---|
| **GitHub's mail**: "Watch", releases only | 0 | **taken**, as a default that the user did not object to. It tells of bugfixes too, so the version's middle part has to be looked at |
| General in the web UI shows the version that runs, beside both ways to update | about 3 | not taken |
| The web UI asks GitHub for the newest release and says when its minor is higher | more: a request to the internet, its failure | the only one that reaches who does not look. Later, if missed |
| `install-host.sh` or the command says it | – | neither runs by itself |
| CI moves `1.4` on for security updates after `1.5` is out | much: two lines of code kept alive | not proposed |

<a id="balance"></a>
## The balance

Against today's code at `3fe72bbc`. The host's part is counted, by the patch that the third PoC ran with ([lab/level2](../../../lab/level2/README.md#balance-of-the-decided-form)); the other rows are estimates.

| | Lines |
|---|---|
| The host's part, as the PoC's patch has it | −256 +118: **−138** |
| Goes besides, not taken out by the patch: what nothing calls any more in `stack.py`, about 35; the removal of old images (STK-13, dropped), 10 | about −45 |
| CI: the new program in place of the archive's swap ([08](08-release-numbers.md#what-goes-of-todays-ci)) | about −10 to −15 |
| Tests of the units' listing | about +50 |
| **Together** | **about −130 to −145** |

- **The sum of the rows is about −145**, the PoC's figure. The range is the one that the task for this update gave, without a breakdown of its lower end. Not in the sum: the one merged file (about the same number of lines, by the PoC's estimate) and the sentence on `docker-init` (0 to 2).
- **This page had estimated −215.** The difference of 70: CI gets shorter by about 12 lines, not by 45, and the host's part by about 183, not by 220. The tests' 50 lines are in both.
- **What goes:** the staging, the unit, the digests' list, the swap of the archive, `unpushed` but for its comparison, the loop. **What comes:** the version worked out by CI, two tags for each image, a list of paths, `VERSION`, the last command of `install-host.sh` and the writing of the options before it.
- **Against the other ways** we have estimates alone, of the kind that gave −215 here: −200 for the tag `main`, −240 for one counter for all releases. So the scheme costs about 25 lines more than the counter; for that a bugfix is one command and touches only what changed.
- **Not counted:** CI's tests; moving the jobs' kinds, which adds nothing.
- Once, then deleted: the migration script, about 100.

<a id="carries-over"></a>
## What the first two PoCs show for it

The third PoC, below, has since run what this table calls open, but for ASM-96.

| | Carries over | Does not |
|---|---|---|
| [050](../../../lab/050-main-tag/README.md) (a), (b) | **for a bugfix all of it**: `1.4` is a moving tag as `main` was. Only the changed image's containers are made anew, an open run goes on, nothing new changes nothing | for a minor: all containers at once (ASM-94). And `pull_policy` in the file, where (a) had the flag (ASM-100) |
| 050 (c), (d) | a boot and Docker's restart ask no registry; without it nothing is touched | |
| 050 (e) | three lines in `install.sh`, two in the broker, also without the stack's unit | `--pull missing` there was tried with `main`; the sign by which a clone is known is new |
| 050 (f) | what happens if the rule for minors misses something | **the case itself is gone for a minor** |
| 050, ghcr.io | fetching without a login | a tag moved there, and CI making them (ASM-96) |
| [051](../../../lab/051-web-server-last/README.md) | all. A bugfix makes the web server anew only where its image changed, **a minor always**: one that is installed without the address leaves the web UI down until the command is run again | |
| [040 to 049](../decisions.md#carries-over) | mounts, boot, units, Docker's restart | |
| [`docker-init`](../decisions.md#docker-init) | the cause unexplained as before; what helps is known | |

## Assumptions, all shown by the third PoC

| ID | In short | Status |
|---|---|---|
| ASM-94 | a minor: `install-host.sh` ends with the command, all containers anew at once, an open run goes on | `doable` ([lab/066](../../../lab/066-minor-update/README.md)) |
| ASM-95 | `install.sh`, an older archive's too, and a new run bring no older image, and an option's change fetches none | `doable` ([lab/067](../../../lab/067-no-older-image/README.md)) |
| ASM-97 | a clone's file fetches nothing and its update works | `doable` ([lab/069](../../../lab/069-install-from-clone/README.md)) |
| ASM-100 | a bugfix by the plain `up -d`, on the real stack | `doable` ([lab/065](../../../lab/065-bugfix-update/README.md)) |

**Their limits:** stand-in hosts, a registry of the lab's in place of ghcr.io, the lab's patch in place of the product's code, four files in place of one. A minor that takes a container away, and a machine that goes from an archive to a clone or back, were not run. After each step the broker's two units were there alone.

**Confidence:** high for what Compose does (tried) and for both updates, on stand-in hosts; medium for the lines, and for the one merged file, which nobody has run.
