**Feasibility:** open

# A later move to NVIDIA OpenShell

The user wants it kept possible. What OpenShell is, how our parts map to it and why it was not recommended is [pull request #573](https://github.com/ssvenb/claude-sandbox/pull/573)
(a draft, read at `240b21d4`; cited here as **#573** with the page's name). Its findings are for v0.1.14; the deployment files were read here at **v0.1.15** (2026-12-30), where the compose file is the same.

## In short

**Level 2 fits it best, level 3 hardly matters to it, and images for each service would partly be thrown away.** OpenShell's own compose file is built like level 2: a preparing container, state on disk, images by name, Docker's
restart policy. The one real conflict, who holds Docker's socket, comes with the gateway whatever we choose now.

**After the PoC** (inference): the first step, the mounts from disk without a published file, carries over whole and blocks nothing. What makes level 2 *easier* here, the gateway and its settings arriving in one artifact, comes with publishing, which can be added when such a move is decided. The user has [decided](../decisions.md) for that first step, with a fixed tag for each release. A gateway's file and settings would then come with the archive, as ours do.

## What OpenShell expects of a deployment

**Fact**, from its `deploy/docker/docker-compose.yml` and `gateway.toml` ([os-compose]):

- A `gateway` container, user 0, `restart: unless-stopped`, **with `/var/run/docker.sock` mounted**.
- An `init` container that writes keys once; the gateway waits for it (`service_completed_successfully`).
- `/var/lib/openshell` of the host mounted **at the same path**, since Docker resolves the sandboxes' mounts there.
- Its settings in a file beside the compose file; the supervisor's and the sandbox's image are named there, with `latest`.
- "Sandbox containers are managed by the gateway, not by this Compose file", as our runs are by the sandbox service.
- **Updates.** For 0.1.0 all parts had to come "from the same release" and every sandbox be made anew ([os-010]). v0.1.15 wants gateways upgraded before supervisors ([os-0115]). There is a release about every week (#573, 01-openshell).

## Each choice against it

| Choice | A later move gets | Why |
|---|---|---|
| **Level 1**: images only | **a little harder** | the gateway brings a file and settings of its own that change with its releases; each such change would need install-host.sh |
| **Level 2**: images and file | **easier** | the gateway, its settings and matching digests arrive as one set in the artifact. State on disk and a preparing container are its own pattern. An inline settings file needs a version label, as Compose does not notice a change ([E3b](../experiments/compose.md#e3b)) |
| **Level 3**: the broker too | **neither** | see below |
| **An image for each service** | **neither, with waste** | OpenShell brings its own images. The credential proxy is what it would replace first (#573, 04-adopting), so an image for it is work for the bin |

### The conflicts that #573 names

| Conflict | What our choice changes |
|---|---|
| **Docker's socket** | With OpenShell's own driver the gateway has it, and all credentials with it. Then STK-14, SEC-110 and SEC-111 must change **for the gateway**, and level 3's argument against our broker in a container loses its weight. With a driver of ours on our broker (#573's way round, untested) our broker stays the only holder, and the gateway needs a socket to it, whether the broker is a unit or a container: OpenShell takes an external driver over a unix socket and does not supervise it ([os-drivers]) |
| **Root, Docker, VPN in the sandbox** | nothing. No level touches it |
| **Agents that outlive a restart** | The gateway stops all sandboxes when it stops. So **the one command would end every agent whenever a release brings a new gateway**, at every level. It must not do so in passing: Compose leaves the gateway alone while its digest is the same (ASM-64), so a new gateway belongs in a release of its own, or in a compose project of its own |

## What to keep, what not to build now

| Carries over | Would be thrown away or redone |
|---|---|
| the compose file from a registry (if it is published), digests as one set, the guard, the host's values in `.env` | an image for the credential proxy or for each service |
| secrets and state mounted from disk, no staging in `/run` | the broker's work for **agents'** containers: mounts by checked paths, features, attachments. Do not rebuild it for a container now (item 1 of [level 3](04-broker-container.md#the-work)) |
| no unit for the stack; Docker's restart policy | — |
| the broker for the runs' **executors** (#573: "the broker stays") | — |

**So:** decide level 3 together with OpenShell, not before. The question "may a container hold Docker's socket?" is the same one, and is then asked once.

## Assumption

| ID | In short |
|---|---|
| ASM-64 | with the gateway in our project, an update of our images alone leaves it and its sandboxes running. Only if a move is planned |

**Confidence:** high for its files, medium for the fit: nothing of OpenShell was run, here or in #573.
