# What 040 to 051 share: a stand-in host with the stack on it, the level-2 way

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
| [tags.py](tags.py) | for 050 and 051, the path that was decided after 040 to 049: the file on disk, the images by the moving tag `main`, nothing published, no loop for a late address |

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
