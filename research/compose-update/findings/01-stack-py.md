**Feasibility:** open

# What `stack.py up` does around Compose, and what could take its place

Code at `3fe72bbc`; `stack.py` is `src/broker/stack.py`. The first two columns are **fact**; the third is **inference** from the experiments named.

**In short:** most of it exists because the mounts are staged in `/run` and the file is rendered for each host. With the files mounted from disk and the host's values
in variables, plain Compose does the rest, but for four things: noticing a changed secret, removing strangers' containers, waiting for a late address, and clear error messages.

## The mounts

| Today | Why | With plain `docker compose up` |
|---|---|---|
| Key, tokens, `passwd`, authorities, environment file, sign-in's settings, certificates: opened below `/var/lib/claude-sandbox/<uid>`, then bind-mounted under `/run/claude-sandbox-stack` (`mount`, `put`) | one way for all sources (SEC-109) | **Name them where they lie.** The directory is root's, 0700; Docker opens it as root. No staging needed |
| Directories of the stack's volume: the same | a container may have left a link there | **The volume with a subpath**, `external` so that Compose never removes it. Docker refuses a link out of the volume ([E2](../experiments/volumes-and-boot.md#e2)). **One inside it is followed** ([E2b](../experiments/volumes-and-boot.md#e2b)), so no container may write where another's mount lies. One does today: [the home copies](#homes) |
| Missing directories made as NAME's (`make`) | first start, new service | a preparing container, or the host part once |
| `/run/claude-sandbox`, the broker's socket directory | the socket unit makes it | unchanged while the broker is a unit |

After a boot `/run` is empty, so Docker's own restart fails until the unit has run ([ARCHITECTURE.md](../../../spec/ARCHITECTURE.md#the-stack), and
[E4](../experiments/volumes-and-boot.md#e4)). **This staging is the one reason why the stack needs a unit.**

<a id="homes"></a>
### The home copies have to move first

**Fact.** The agent service has `state/agent` of the volume mounted to write to; the sandbox service has `state/agent/homes`, which lies inside it (`src/broker/compose.yml`, lines 88 and 104). It is the one such pair in the file.
With subpaths, whoever took over the agent service could put the link `homes -> ../credentials` there. [E9](../experiments/volumes-and-boot.md#e9) did it: once restarted, the sandbox service's stand-in **had the credentials' directory, and could write to
it**. The signing key is in there, which nothing but the credentials service is to have (SEC-140). Today `stack.py` refuses the link (`make()`, SEC-109), and SEC-128 gives each container only its own directories.

| Way out | |
|---|---|
| **The home copies beside `agent/`**, as `state/homes`, mounted in both containers at the path they have now (recommended) | no container can write where another's mount lies. Tried in E9: the sandbox service's stand-in still had the copies. Changes where the broker looks (`in_volume`), the table of the volume in ARCHITECTURE.md, and moves one directory once |
| Look for links before each start | not at a boot, where Docker starts by itself, and too late for a link that is put there afterwards |
| Accept it | a taken-over agent service would reach the signing key: a real loss against today |

What lies deeper is the broker's (a run's home copy, its volumes), which goes on opening each path itself. Whether the real file has no second such pair, also after later changes, should be a test like that for STK-14.

## The file and the options

| Today | With plain `docker compose up` |
|---|---|
| Rendered for each host: uid, gid, address blocks (`render`) | variables in a `.env` beside the file, written once |
| The drivers' containers from their manifests, checked (`of_a_driver`, `keeps_apart`) | the same for every host: rendered in CI, or as today by install-host.sh |
| Options (STK-28) checked, kept, and turned into a second file at each `up` (`checked`, `keep`, `with_options`) | the same program writes `.env` and an override file **when an option changes**, not at each start |
| `--skip`: the containers taken out (`!reset null`) | Compose profiles named in `.env` ([E1b](../experiments/compose.md#e1b)). Not an override: one for a container that a later release has no more would break it (inference) |
| Images by digest, fetched and tagged (`fetched`, STK-05) | digests in the file (level 2), or a moving tag (level 1). A run's containers use `claude-sandbox-runs` by that name; the broker would go by the image of the `jobs` container |

## What makes a container anew (STK-06)

| Change | Plain Compose |
|---|---|
| image, definition, log level | notices ([E3](../experiments/compose.md#e3)) |
| what a mounted file holds | **does not notice**, for bind mounts, `secrets:` and `configs:` alike ([E3](../experiments/compose.md#e3), [E3b](../experiments/compose.md#e3b)). The digest labels stay, their values written into `.env` by whoever writes the file |
| a container that hangs on a network that is gone (`stranded`) | **fails** until `--force-recreate` ([E4](../experiments/volumes-and-boot.md#e4)). The broker has all members leave a network first (NET-07), so this is a rare race: ASM-60 |

## The checks

| Check | Plain Compose |
|---|---|
| taken port (STK-17) | Docker's own message, and only at the start, after the containers were replaced. In an update the ports are the stack's already |
| Docker's version (STK-15) | none; a release that needs more says so by [the guard](02-mechanisms.md#the-guard) |
| strangers with the project's label (SEC-121) | none. The broker makes no such container (SEC-119), so what is left is one that somebody with root made. The effect was a service that is down with status 0 |
| late address (STK-31) | **Docker does not try again** ([E4](../experiments/volumes-and-boot.md#e4)). The broker's loop stays, and starts the container that is there: ASM-56 |
| missing sign-in image left out | none; the update fails and what ran goes on ([E7](../experiments/compose.md#e7)) |
| ready (STK-06) | `up --wait`. The sign-in has no health check, so "running" has to do |
| start order (NET-06) | kept in `up` by `depends_on`. After a boot or Docker's restart all start at once, but then no run is left to reconnect |

## What stays in our code

Lines of functions in `stack.py`, counted 2026-12-30 (853 of 1,236 lines; the rest is comments, constants and glue).

| Part | Lines | Levels 1 and 2 |
|---|---|---|
| staging | 100 | goes |
| strangers, ports, late address, Docker's restart | 170 | mostly goes; the late address stays |
| fetch, up, restart | 68 | shrinks to calls of Compose |
| rendering and the manifests' checks | 155 | level 1: stays; level 2: moves to CI |
| options | 282 | stays |
| status, export, import, keys | 78 | stays |

## Assumption

| ID | In short |
|---|---|
| ASM-65 | with the home copies moved, no container can lead another's mount elsewhere |

**Confidence:** high for the table of today's work, medium for what goes: nobody has written it.
