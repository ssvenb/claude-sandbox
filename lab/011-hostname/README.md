---
tests: [ASM-11]
verdict: confirmed
---

# 011: the hostname, and so gcp-vm's host_id, under host networking

Rebuilds the wiki's [E5](../../research/docker-stack/experiments/e5-hostname.md) under `lab/`, with
Python's `socket.gethostname()` (what the gcp-vm broker calls) and the label computed as
`plugins/gcp-vm/host/broker.py:304-306` does (`sha256(f"{gethostname()}:{uid}")[:12]`, re-implemented
in `host_id.py`, not imported).

## Assumption

> A container on host networking gets the host's hostname from `gethostname()`, so the gcp-vm broker's `host_id` label stays the same as on the host.

Source: [ASM-11](../../research/assumptions.md), page [findings/05-networking.md](../../research/docker-stack/findings/05-networking.md).

## Hypothesis

`host_id` computed on the host and in host-network containers (fresh, re-created, with the A′ flags)
is identical; in bridged containers it differs and changes with each re-creation. It fails if any
host-network container gives another value.

## Criteria

- **Confirmed**: every host-network container's `gethostname()` and `host_id` equal the host's.
- **Refuted**: any differs.

Controls: bridge (expected to differ and drift); bridge with `--hostname` set to the host's (the
fix a bridged host side would need).

## Timebox

15 minutes. Used: about 5.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic.
- `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`, host
  Python 3.13.5. Standard library only (`deps.txt`). All runs as uid 999 (the label includes the uid).
- Nested sandbox: this sandbox is a container in a user namespace (uid 0 → 100000, 65536 ids) with its
  own dockerd; user `node` uid 999 gid 1000 in the docker group. "The host" is the sandbox.

## How to run

`./run.sh` (output in `results/run.log`).

## Results

Raw: [results/run.log](results/run.log).

```text
  [host] gethostname()='e32f43418a4f' uid=999 host_id=433674d4fdac
  [host network, 1st container] gethostname()='e32f43418a4f' uid=999 host_id=433674d4fdac
  [host network, re-created] gethostname()='e32f43418a4f' uid=999 host_id=433674d4fdac
  [host network, A' flags] gethostname()='e32f43418a4f' uid=999 host_id=433674d4fdac
  [bridge, 1st container] gethostname()='9187ad725ced' uid=999 host_id=95886a63166f
  [bridge, re-created] gethostname()='7e0a8732095a' uid=999 host_id=3abea5466315
  [bridge, --hostname set to the host's] gethostname()='e32f43418a4f' uid=999 host_id=433674d4fdac
  host: uts:[4026533181]
  host network: uts:[4026532584]
```

**Observations**: host network gives the host's name and the same `host_id`, across re-creation and
with the A′ flags. Bridge gives the container id, a new one each time. The host-network container has
a UTS namespace of its own, filled with the host's name.

**Inference**: because the UTS namespace is the container's own, the name is copied when the
container starts: a later rename of the host reaches the container only when it is re-created (not
tested here; renaming would have changed the shared sandbox's hostname).

## Verdict

**Confirmed.**

## Limits

- Nested sandbox (the "host" name is the sandbox container's id). A host rename while the container
  runs was not tested (see the inference).
- The uid is the user's in both cases; a container run as another uid would change the label anyway.

## Implications for A′

With host networking and `--user <uid>`, the gcp-vm broker keeps sweeping the VMs the host-side
code made before the move (VM-83). After renaming the host, restart the host-side container.
