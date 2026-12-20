---
tests: [ASM-09]
verdict: confirmed
---

# 009: reaching an agent's 127.0.0.1-published port from the host-side container

Rebuilds the wiki's [E3](../../research/docker-stack/experiments/e3-loopback.md) (a)–(c) under `lab/`,
adding the A′ flags and the bridge gateway address.

## Assumption

> A container on host networking reaches an agent container's port published on `127.0.0.1`, and a bridged container, with or without `host.docker.internal:host-gateway`, does not.

Source: [ASM-09](../../research/assumptions.md), page [findings/05-networking.md](../../research/docker-stack/findings/05-networking.md).

## Hypothesis

An "agent" container publishes port 8000 on `127.0.0.1::` (as `sandbox_api`'s `PORT` `host_ip`
default does). HTTP probes get 200 from the host and from host-network containers (with the A′
flags too), and a refusal from bridged containers dialling `127.0.0.1`, `host.docker.internal`
(host-gateway) or the bridge gateway. It fails if a host-network probe fails or a bridged one succeeds.

## Criteria

- **Confirmed**: host network → 200; every bridged variant → no connection.
- **Refuted**: otherwise.

## Timebox

20 minutes. Used: about 5.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2, default userland proxy settings), kernel 6.8.0-136-generic.
- `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`
  (`python3 -m http.server` as the agent, `probe.py` as the web UI's relay). Standard library only (`deps.txt`).
- Nested sandbox: this sandbox is a container in a user namespace (uid 0 → 100000, 65536 ids) with its
  own dockerd; user `node` uid 999 gid 1000 in the docker group. "The host" is the sandbox.

## How to run

`./run.sh` (output in `results/run.log`).

## Results

Raw: [results/run.log](results/run.log).

```text
agent's port published on 127.0.0.1:32768 (127.0.0.1:32768 )
  [the host itself] http://127.0.0.1:32768/ -> 200
  [host network] http://127.0.0.1:32768/ -> 200
  [host network, A' flags] http://127.0.0.1:32768/ -> 200
  [bridge, 127.0.0.1] http://127.0.0.1:32768/ -> URLError <urlopen error [Errno 111] Connection refused>
  [bridge + host-gateway] http://host.docker.internal:32768/ -> URLError <urlopen error [Errno 111] Connection refused>
  [bridge, the bridge gateway 172.17.0.1] http://172.17.0.1:32768/ -> URLError <urlopen error [Errno 111] Connection refused>
```

**Observations**: as hypothesised, in every case.

**Inference**: the web UI's relays and 3-second probe (`127.0.0.1:<published>`) keep working only
when the web server runs on host networking; a bridged web UI would need the agents' ports
published on a non-loopback address, which every container on that bridge could then reach.

## Verdict

**Confirmed.**

## Limits

- Nested sandbox with its own dockerd; a real host's Docker (and e.g. `userland-proxy: false`,
  firewalls, or `net.ipv4.conf.*.route_localnet`) was not tried. IPv4 only.

## Implications for A′

Host networking for the host-side container is required, as the research says; keep it in root's
unit's fixed flags (it is also why `--userns host` is needed on userns-remap hosts, ASM-14).
