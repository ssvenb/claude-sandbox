# What 040 to 049 share: a stand-in host with the stack on it, the level-2 way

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

**The images are the real ones** of `ghcr.io/ssvenb` for commit `3fe72bbc`, by digest (`release.py`, `IMAGES`), with one thing put in: the recipe of the agent's image in `claude-sandbox-services` is a small one,
whose program prints a numbered line each half second and answers what is typed. "Another image" in a release is the same with one file more.

**What it is not:** a stand-in host is a privileged container, in a sandbox that is itself one (kernel 6.8.0-163, user namespace). Its boot is a new PID 1 with an empty `/run`; 042 has a virtual machine with a kernel of its own besides.

Run on 2026-12-30: 8 cores, 23 GB. Each `run.sh` starts what it needs; `registry.sh down` and `docker rm -f $(docker ps -aq --filter name=csl2-)` leave nothing.

## Net balance of level 2, as tested

Lines of today's code counted at `3fe72bbc` (functions of `src/broker/stack.py`: 953 lines in all); what comes is an estimate. Details in each experiment's "What it needs in the product".

| | Lines |
|---|---|
| **Goes from the host**: the staging (95), `up`/`start`/`restart`/`fetched` down to calls of Compose (about 48), strangers, `make-way`, `back`, ports (114), the late address (36), `with_options` (34), the unit (about 25), the template's version check (about 20), `install.sh`'s part in an update (about 30) | about −400 |
| **Comes to the host**: writing `.env` and `host.yml` (50), the volume's directories (15), the runs' image and the home copies' place in the broker (4), the sysctl's file (3), Sysbox without a snapshot (5), the web driver's options from its environment (10), the guard (2) | about +90 |
| **Moves from the host to CI**: rendering, the manifests' checks | 155 |
| **Comes to CI**: the file for every host, publishing it, tests of both and of the units' listing | about +130 |
| **Stays**: options and their checks, keys, tokens, status, export and import | about 430 |
| **Once**: the migration script, then deleted | about 100 |

Of moving parts, the unit, the staging under `/run` and the late address's loop go; the published artifact and root's three files in place of one come.

**Simpler than today on the host, clearly. Over all, moderately.** Nearly all of the gain comes from **mounting from disk**, which lets the unit go. Publishing the file to a registry is not simpler: it adds a CI step and makes the registry's writer root at each update.
What it buys is one command also where the compose file has changed.
