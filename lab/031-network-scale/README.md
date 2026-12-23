---
tests: [ASM-31]
verdict: confirmed
---

# 031: 300 isolated /28 networks, one container on 150, each operation under 0.5 s

## Assumption

> 300 isolated internal networks with explicit `/28` subnets from one `/16` coexist on one Docker daemon with no change to `default-address-pools`, one container connected to 150 of them accepts a TCP connection on each, and each create, connect, disconnect and remove takes under 0.5 s at that scale.

Source: [ASM-31](../../research/assumptions.md), page
[research/compose-stack/findings/02-networks.md](../../research/compose-stack/findings/02-networks.md)
(address space; N5 of [experiments/n1-networks.md](../../research/compose-stack/experiments/n1-networks.md)
stopped at 60 networks and 10 connects).

## Hypothesis

On a daemon with the default address pools (`DefaultAddressPools: null`), 300 networks made through
the Engine API at the broker's `/v1.41`, each `Internal`, `EnableIPv6: false`, both gateway modes
`isolated` and an explicit `/28` from `10.213.0.0/16`, are all created. One container (uid 1000,
`--cap-drop ALL`, one listener on `0.0.0.0:8000`) joins 150 of them and accepts a TCP connection from a
client on each, the peer address being in that network's `/28`. Every single create, connect,
disconnect and remove takes under 0.5 s. It fails if a create fails, a connection fails, or one
operation takes 0.5 s or more.

## Criteria

- Confirmed: 300 created, 150/150 connections accepted with the right peer subnet, max of each
  operation < 0.5 s, on every daemon tried.
- Refuted: any of them fails.
- Inconclusive: the stand-in cannot run it.

## Timebox

30 minutes. Used: about 25.

## Setup and versions

- Stand-in hosts: privileged `docker:dind` containers with their own dockerd, as in
  [025](../025-isolated-host-out/README.md) ([stand.sh](stand.sh), [Dockerfile](Dockerfile), pinned digests):
  Engine 29.10.2 with the iptables backend, 29.10.2 with nftables, and 28.0.4 (iptables). They run in this
  sandbox: Docker 29.10.2 in a Sysbox user namespace, kernel 6.8.0-136-generic. Inner image
  `python:3.12-alpine` (pinned).
- [scale.py](scale.py) runs inside the stand-in and times each Engine API call (`http.client` on the unix
  socket, as the broker does). The 300 networks are created, the service container is started on the first,
  and connected to the 2nd..150th (149 timed connects). A client container, started on the 300th
  network, is connected to each of the 150 in turn and connects to the service's address there. The
  answer is the peer address the service saw, checked against that network's `/28`. Then the 149
  disconnects and the 300 removes are timed.

## How to run

`./run.sh` (about 12 minutes for the three daemons). Writes `results/run-<engine>-<backend>.log` and
`results/series-<engine>-<backend>.json` (every operation's time, in order).

## Results

Raw: [results/run-29-iptables.log](results/run-29-iptables.log), [results/run-29-nftables.log](results/run-29-nftables.log),
[results/run-28-iptables.log](results/run-28-iptables.log); per-operation series in `results/series-*.json`.

Every daemon: `default-address-pools: null`, `created 300 networks; networks now on the daemon: 303`,
`service on 150 networks, 150 interfaces besides lo`, `TCP connections accepted on 150 of 150 networks;
failures: []`, `ALL_UNDER_0.5s True`.

Seconds per operation (median / p95 / max; first tenth's median → last tenth's median):

| Daemon | create (300) | connect (149) | disconnect (149) | remove (300) |
|---|---|---|---|---|
| 29.10.2 iptables | 0.063 / 0.078 / 0.115 (0.054 → 0.075) | 0.144 / 0.168 / 0.196 (0.143 → 0.144) | 0.049 / 0.065 / 0.106 | 0.081 / 0.099 / 0.118 |
| 29.10.2 nftables | 0.057 / 0.065 / 0.078 (0.055 → 0.060) | 0.141 / 0.166 / 0.179 (0.126 → 0.159) | 0.057 / 0.068 / 0.101 | 0.048 / 0.060 / 0.071 |
| 28.0.4 iptables | 0.056 / 0.071 / 0.092 (0.056 → 0.060) | 0.156 / 0.237 / **0.342** (0.125 → 0.181) | 0.063 / 0.085 / 0.095 | 0.080 / 0.095 / 0.114 |

## Verdict

**Confirmed** in the stand-ins. 300 broker-style isolated `/28` networks coexist with the default pools
untouched, one container on 150 of them answers on each, and the slowest single operation is 0.34 s
(a connect on Engine 28.0.4). On 29.10.2 nothing exceeds 0.2 s.

## Limits

- Nested daemons in a sandbox, not a real host. A host's other firewall rules (ufw, firewalld) and
  many other containers would add to each operation.
- **Times grow with count.** Connect grows with the number of networks the container is already on:
  on 28.0.4 from 0.125 s to 0.181 s (median of the first and last tenth), on 29.10.2 nftables from 0.126 s
  to 0.159 s, and flat on 29.10.2 iptables. Create grows slightly with the number of networks (0.054 →
  0.075 s on 29 iptables). At 150 networks, 28.0.4's p95 connect (0.24 s) is half the bound.
  Several hundred per container was not tried.
- One client connected at a time; no concurrent operations (the sandbox service would make a run's
  three networks and connects in a row, others' runs in parallel).

## Implications

- The broker can allocate explicit `/28`s from its own range with no `daemon.json` change
  ([findings/02](../../research/compose-stack/findings/02-networks.md) way 1). 300 networks are about 100
  runs at 3 each.
- A run's start costs 3 creates and about 6–8 connects: roughly 1–1.5 s in sequence at these times,
  which matches the design's estimate of 1–1.5 s added per run start.
- The services that join every run's networks (sandbox, credproxy …) at 150 concurrent runs' networks
  are at the measured scale. Beyond that, connect time keeps growing on Engine 28 and should be measured
  again.
