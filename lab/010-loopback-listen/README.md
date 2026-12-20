---
tests: [ASM-10]
verdict: confirmed
---

# 010: the web server in a host-networked container, listening on 127.0.0.1

Rebuilds the wiki's [E3](../../research/docker-stack/experiments/e3-loopback.md) (d)–(e) under `lab/`,
with the A′ flags, more bridged variants, and a `0.0.0.0` control.

## Assumption

> A server in a host-networked container listening on `127.0.0.1:<port>` is reachable from the host's loopback and not from a bridged container.

Source: [ASM-10](../../research/assumptions.md), page [findings/05-networking.md](../../research/docker-stack/findings/05-networking.md).

## Hypothesis

A server run `--user 999:1000 --userns host --network host --init --cap-drop ALL --security-opt
no-new-privileges` on `127.0.0.1:18710` answers the host's loopback, and refuses bridged containers
(via host-gateway, the bridge gateway, or their own loopback). It fails if the host cannot reach it
or a bridged container can.

## Criteria

- **Confirmed**: host loopback → 200; every bridged variant → no connection.
- **Refuted**: otherwise.

Control (expected to "lose" the isolation): the same server on `0.0.0.0:18711` is reachable from a
bridged container through the gateway, showing the probes would detect a reachable port.

## Timebox

20 minutes. Used: about 5.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic.
- `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`.
  Standard library only (`deps.txt`).
- Nested sandbox: this sandbox is a container in a user namespace (uid 0 → 100000, 65536 ids) with its
  own dockerd; user `node` uid 999 gid 1000 in the docker group. "The host" is the sandbox.

## How to run

`./run.sh` (output in `results/run.log`).

## Results

Raw: [results/run.log](results/run.log).

```text
--- listening on 127.0.0.1:18710
  [the host's loopback] http://127.0.0.1:18710/ -> 200
  [another host-network container] http://127.0.0.1:18710/ -> 200
  [bridged, host-gateway] http://host.docker.internal:18710/ -> URLError <urlopen error [Errno 111] Connection refused>
  [bridged, gateway 172.17.0.1] http://172.17.0.1:18710/ -> URLError <urlopen error [Errno 111] Connection refused>
  [bridged, its own 127.0.0.1] http://127.0.0.1:18710/ -> URLError <urlopen error [Errno 111] Connection refused>
--- control: listening on 0.0.0.0:18711
  [the host's loopback] http://127.0.0.1:18711/ -> 200
  [bridged, gateway 172.17.0.1] http://172.17.0.1:18711/ -> 200
```

**Observations**: as hypothesised. Another host-network container also reaches it, as any host
process can. The `0.0.0.0` control is reachable from the bridge.

**Inference**: under host networking the web UI's bind semantics are the host's: `127.0.0.1`
(WEB-02's default) stays local, and `--bind HOST` / oauth2-proxy's `0.0.0.0:4180` are as exposed as
today, agent containers on the bridge included (unchanged from a host process).

## Verdict

**Confirmed.**

## Limits

- Nested sandbox; IPv4 only; no host firewall rules tested. Agent containers are on the default
  bridge here; user-defined networks were not tried (same routing to the gateway).

## Implications for A′

The web UI's login rule (WEB-144: a login on loopback, none with `--bind`) keeps its meaning in A′.
Nothing new is exposed by moving the web server into a host-networked container.
