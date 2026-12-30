---
tests: [ASM-73]
verdict: inconclusive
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

120 minutes.

## State

**Not finished.** Written on 2026-12-30, before a restart of the sandbox; no result yet. How to run: [run.sh](run.sh), in [the machine](../openshell-vm/README.md).
