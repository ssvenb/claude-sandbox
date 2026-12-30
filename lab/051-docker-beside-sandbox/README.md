---
tests: [ASM-73]
verdict: confirmed
---

# 051: Docker's client in the sandbox, `dockerd` beside it

## Assumption

> From an OpenShell sandbox with the stock Docker driver, as a user without root, against a `dockerd` in a Sysbox container beside it, whose API is published on the host with mutual TLS and allowed as a `tcp` endpoint of `host.openshell.internal` with `tls: skip`, each of these succeeds: `docker run -it` with input typed into it (attach), `docker exec`, `docker build` of a directory of the workspace, a connection to a TCP port of a test container that is published out of a range the policy lists, and `docker run -v` of the workspace, a volume mounted at the same path in the sandbox and the Sysbox container, with a file written on each side read on the other. Refuted for each that fails; the published port may be reached at the host's name in place of `localhost`.

Source: [ASM-73](../../research/assumptions.md), page [research/existing-projects/findings/07-docker-sidecar.md](../../research/existing-projects/findings/07-docker-sidecar.md).

## Hypothesis

Docker's API with its hijacked connections passes a `tcp` endpoint with `tls: skip`, so attach, exec and build work; published ports work where the policy lists the range; a labelled volume mounted at one path on both sides makes bind mounts work. It fails if an upgraded connection is cut, a build's session does not open, a listed port is not reachable, or a file does not appear on the other side.

## Criteria

- **Confirmed:** each of the five succeeds from the sandbox as a user without root.
- **Refuted:** for each of the five that fails. If Sysbox cannot run here, the daemon's container is a stand-in, which is said in the verdict.
- **Inconclusive:** neither could be shown here.

## Timebox

120 minutes. Used: about 30.

## Setup and versions

- OpenShell v0.1.15 as in [050](../050-open-internet-proxy/README.md#setup-and-versions), in [the machine](../openshell-vm/README.md) (KVM, kernel 6.12, Docker 29.10.2).
- The sidecar: `docker:29-dind` (29.10.2) under **real Sysbox 0.7.2**, not privileged, root in it is host user 165536. API with mutual TLS on the host's bridge address, port 2376.
- The client: Debian's Docker CLI 26.1.5 with buildx, user 1000, no capabilities.
- The workspace is one volume at `/work` on both sides.

## How to run

`./run.sh` on a host with Docker 28 or later and Sysbox (`RUNTIME` and `DINDARGS` are there for a try without Sysbox, which was not made).

## Results

Raw: [results/run.log](results/run.log).

| Check | Observed |
|---|---|
| **Attach**, `docker run -it` with typed input | works: a terminal, the answer, exit code 3 passed on. Piped input too |
| **Exec** | works: input, output, exit code 5 passed on |
| **Build** of a directory of the workspace | works, with BuildKit |
| **Published port** | `docker run -p 80` picked 42000 out of the listed 42000 to 42009; it answers at `host.openshell.internal:42000`. Not at `localhost`; a forwarder of 10 lines in the sandbox brings that back. A port outside the list is refused |
| **Bind mount** of the workspace | works both ways. User 1000 is user 1000 on both sides; what the container writes as root belongs to root, and the agent may delete it in its own directory |

Seen beside the assumption:

- A bind mount of a path that only the sandbox has (`/tmp/only`) gives an empty directory, without an error.
- A set-uid root program, made in `/work` by a test container, gives the agent no root: it runs as user 1000. One program, one try; not a full test of ASM-67.
- Without the client certificate the daemon refuses.

## What it took beyond the defaults

All stock settings, no patch:

- Gateway: `allow_driver_config = true`, so that a volume can be mounted, and the two approval labels on the volume.
- Policy: `tls: skip`; every port of the range listed one by one; `/work`, `/dev/ptmx` and `/dev/pts` writable. **Without the last two no program in the sandbox can open a terminal** ("out of pty devices", first run).
- Sidecar: the kernel's port range narrowed to the published one.

## Verdict

**Confirmed**, each of the five.

## Limits

- The whole range is published on the host for each run, so two runs need two ranges. Ten ports were used here; larger lists were not tried.
- Not tried: Testcontainers, compose, images kept between runs.
- The sidecar had the machine's open way out. OpenShell does not control it.

## Implications

- Condition 2 of option A holds. **Rule 45** (no published port across a container's boundary) would change: each run publishes the API and a range of ports on the host's bridge address.
- Tests that say `localhost` need the forwarder.
