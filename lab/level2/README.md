# What 040 to 049, 065 to 070, 075 and 076 share: a stand-in host with the stack on it, the level-2 way

No experiment of its own. It lies here once, since ten copies of it would be the larger part of those experiments. The standard library of Python 3.13 and Docker are all it
needs; it imports nothing of the product, and runs what of it is to be tested (the two installers, the broker, the images) as it is.

| File | What it is |
|---|---|
| [registry.sh](registry.sh) | `registry.lab`: whoever has no login may read, only `ci` may publish. TLS by an authority of the lab's own. Builds the host's image. `registry.sh down` removes it |
| [Dockerfile](Dockerfile) | the host: Debian trixie with systemd 257 as PID 1, Docker Engine 29.10.2, Compose 5.8.1, a user `nina` (1234:1235) |
| [release.py](release.py) | a release: the product's own file (`stack.py render`), made the same for every host, each image by digest, published as an OCI artifact |
| [host_part.py](host_part.py) | root's part, once: the secrets, the volume's directories, `/etc/claude-sandbox/{compose.yml,host.yml,.env}` |
| [patch_product.py](patch_product.py) | what of the product is another at level 2, in the host's copy alone: 2 places of `install-host.sh` and the broker's code |
| [units.py](units.py) | the listing of every unit and unit file of ours |
| [lab.py](lab.py) | the harness: hosts, the command, a run whose agent answers and counts |
| [tags.py](tags.py) | for 075 and 076, the path that was decided after 040 to 049: the file on disk, the images by the moving tag `main`, nothing published, no loop for a late address |
| [decided.py](decided.py) | for 065 to 071, the product in the form decided last, made in a copy of a commit's tree: versions, mounts from disk, `install-host.sh` that brings the stack up, no unit. It says in its head what it changes |
| [versions.py](versions.py) | for 065 to 070, releases `X.Y.Z` of that, hosts that install them by the product's own two installers, `run.sh` on a terminal as the open run, and what was down for how long |

**The images are the real ones** of `ghcr.io/ssvenb` for commit `3fe72bbc`, by digest (`release.py`, `IMAGES`), with one thing put in: the recipe of the agent's image in `claude-sandbox-services` is a small one,
whose program prints a numbered line each half second and answers what is typed. "Another image" in a release is the same with one file more.

**What it is not:** a stand-in host is a privileged container, in a sandbox that is itself one (kernel 6.8.0-163, user namespace). Its boot is a new PID 1 with an empty `/run`; 042 has a virtual machine with a kernel of its own besides.

Run on 2026-12-30: 8 cores, 23 GB. Each `run.sh` starts what it needs; `registry.sh down` and `docker rm -f $(docker ps -aq --filter name=csl2-)` leave nothing.

## Net balance of level 2, as tested

Lines of today's code counted at `3fe72bbc` (functions of `src/broker/stack.py`: 953 lines in all); what comes is an estimate. Details in each experiment's "What it needs in the product".

**Level 2 from a clone is untested.** Every experiment here has the published file and a registry's images. A clone builds its images on the machine (STK-39): they have no registry's digest, and no published file names them. The balance has what a clone needs, by the code and not by a run.

| | Lines |
|---|---|
| **Goes from the host**: the staging (95), `up`/`start`/`restart`/`fetched` down to calls of Compose (about 48), what removes strangers and brings back, and the checks of ports (about 69), the late address (36), `with_options` (34), the unit (about 25), `images.json` (about 10) | about −320 |
| **Comes to the host**: writing `.env` and `host.yml` (50), the volume's directories (15), the runs' image and the home copies' place in the broker (4), the sysctl's file (3), Sysbox without a snapshot (5), the web driver's options from its environment (10), the guard (2) | about +90 |
| **Comes to the host for a clone**: a second way, a rendered file on disk with images built there | about +20 |
| **Comes to CI**: the file for every host, publishing it (80), tests of both and of the units' listing (50) | about +130 |
| **Moves from the host to CI**: nothing. CI runs the rendering and the manifests' checks too, but a clone needs them on the host, and `install.sh` reads the manifests by them | 0 |
| **Stays on the host**: options and their checks, keys, tokens, status, export and import (about 430), the rendering (155), **the check that no other container runs before Docker is restarted** and what finds the stack's containers (about 45), the template's version check (about 20) | about 650 |
| **Once**: the migration script, then deleted | about 100 |

| | Host | CI and tests | Together |
|---|---|---|---|
| Level 2, as tested, with a clone's way | about −210 | about +130 | **about −80** |
| The same mounts from disk, the file written by `install-host.sh` as today, for archive and clone alike; nothing published | about −200 | about +50 | **about −150** |

Of moving parts, the unit, the staging under `/run` and the late address's loop go. The published artifact, a second way for clones, and root's three files in place of one come.

**Simpler than today on the host; over all, only a little.** All of the gain comes from **mounting from disk**, which lets the unit go. Publishing the file is not simpler: it costs more lines than it saves, leaves two ways to get the file,
and makes the registry's writer root at each update. What it buys is one command also where the compose file has changed, for an install from an archive alone.

<a id="balance-of-the-decided-form"></a>
## Balance of the decided form

Counted on 2026-12-30, by the patch that 065 to 070 ran with ([decided.py](decided.py) with `--count`, on `3fe72bbc`), where the earlier numbers were estimates.

| | Lines |
|---|---|
| `src/broker/stack.py` | −186 +68 |
| `install-host.sh` | −28 +17 |
| `src/orchestration/host/stack.py`, `installer.py` | −13 +2 |
| `broker.py`, `sandbox_api.py`, `archive.py` | −7 +6 |
| `compose.yml` | −22 +25 |
| **The host's part, as run** | **−256 +118: −138** |
| Goes besides, not taken out by the patch (estimate): what nothing calls any more in `stack.py` (the ports' check, the strangers' removal, `stranded`), about 35; `tidy` of old images, 10 | about −45 |
| CI: the prototype of [071](../071-version-program/README.md) in place of the swap of the archive | about −10 to −15 |
| Tests of the units' listing (the estimate above) | about +50 |
| **Together** | **about −145**, where [page 09](../../research/compose-update/findings/09-version-on-host.md) estimates −215 |

**So it is simpler, by less than was estimated.** The unit, the staging under `/run`, the digests and the loop go. What comes: two files more in `/etc/claude-sandbox` (below), CI's program and its list of paths.

**Four files in `/etc/claude-sandbox`, where one was.** `docker compose -f compose.yml` reads that file and `.env`, and no other. So what `install.sh` says (the port, `--skip`, the sign-in) needs a way in:

| File | Whose | Has |
|---|---|---|
| `compose.yml` | `install-host.sh`'s, 3 lines | `include` of the next two |
| `stack.yml` | `install-host.sh`'s, per minor | the stack, with `X.Y` at each image |
| `options.yml` | root's `stack.py`, by `install.sh`'s options | published ports, the web driver's command line, what `--skip` leaves out |
| `.env` | the same | the log level, the digests of root's files |

A simpler way for the user to weigh (not run): root's program writes one merged `compose.yml` by `docker compose config`, and `.env` goes too. One file, about the same number of lines; what it holds is then no longer the template's text, and `install-host.sh` still has to keep the template beside it.
