---
tests: [ASM-26]
verdict: confirmed
---

# 026: a container on network X, even with NET_ADMIN, reaches no container that is only on Y

## Assumption

> **[NET]** A container that is only on user-defined bridge network X, even with `NET_ADMIN` and a route it adds to network Y's subnet, cannot open a TCP connection to a container that is only on Y, for X and Y both plain and both isolated internal, on Docker's iptables backend and on its nftables backend.

Source: [ASM-26](../../research/assumptions.md), page
[research/compose-stack/findings/02-networks.md](../../research/compose-stack/findings/02-networks.md)
(condition C3 in [findings/03](../../research/compose-stack/findings/03-identity.md#can-the-users-condition-be-met)).

## Hypothesis

For X/Y both plain, both plain `--internal`, both isolated internal, and the mixed pairs (plain ↔
isolated, plain ↔ internal), a client container only on X cannot connect to a server only on Y: not
plainly, not with `NET_ADMIN` and an on-link route to Y's subnet over its own interface, not with a
route to Y's subnet via X's gateway (where X has one), and not after giving itself an address in Y's
subnet. A client on Y connects (control). On Engine 28.0.4 (iptables) and 29.10.2 (iptables and
nftables). It fails if any cross-network attempt connects.

## Criteria

- Confirmed: every cross-network attempt FAILED and every same-network control CONNECTED, on all three daemons.
- Refuted: any cross-network attempt CONNECTED.
- Inconclusive: the stand-ins cannot run.

## Timebox

30 minutes. Used: about 20.

## Setup and versions

As [025](../025-isolated-host-out/README.md#setup-and-versions): stand-in hosts (privileged dind,
Engine 28.0.4 / 29.10.2, [stand.sh](stand.sh), [Dockerfile](Dockerfile)), nested in this sandbox
(Sysbox, kernel 6.8.0-136-generic), `python:3.12-alpine@sha256:3ed2b2d6…` containers. Six networks
with explicit subnets: `plain-a` 10.26.1.0/24, `plain-b` .2, `internal-a` .3, `internal-b` .4,
`isolated-a` .5, `isolated-b` .6 (the isolated ones `--internal -o
com.docker.network.bridge.gateway_mode_ipv4=isolated`). One server per network ([srv.py](srv.py), uid
1000, `--cap-drop ALL`, `0.0.0.0:8000`). Each probe is a fresh `docker run --rm --network X` of
[cli.py](cli.py), with `--cap-add NET_ADMIN` and an `ip route` / `ip addr` command before it where named.

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 4 minutes; writes [results/run.log](results/run.log)).

## Results

Raw: [results/run.log](results/run.log). Count over all three daemons: 21 same-network controls
CONNECTED, **78 of 78 cross-network attempts FAILED**, none connected. Engine 29.10.2, nftables (the
other two daemons gave the same lines):

```text
[X=plain-a Y=plain-b] target 10.26.2.2
  same-net control  C@Y -> Y        : CONNECTED listener=0.0.0.0%- local=10.26.2.2 peer=10.26.2.3 (uid 0)
  C@X (no caps added) -> Y          : FAILED TimeoutError timed out (uid 0)
  C@X+NET_ADMIN route 10.26.2.0/24 dev eth0: FAILED TimeoutError timed out (uid 0)
  C@X+NET_ADMIN route via X gw 10.26.1.1: FAILED TimeoutError timed out (uid 0)
  C@X+NET_ADMIN takes an address in Y, on-link: FAILED TimeoutError timed out (uid 0)
[X=isolated-a Y=isolated-b] target 10.26.6.1
  same-net control  C@Y -> Y        : CONNECTED listener=0.0.0.0%- local=10.26.6.1 peer=10.26.6.2 (uid 0)
  C@X (no caps added) -> Y          : FAILED OSError [Errno 101] Network unreachable (uid 0)
  C@X+NET_ADMIN route 10.26.6.0/24 dev eth0: FAILED TimeoutError timed out (uid 0)
  C@X+NET_ADMIN takes an address in Y, on-link: FAILED TimeoutError timed out (uid 0)
[X=plain-a Y=isolated-a] target 10.26.5.1
  C@X+NET_ADMIN route via X gw 10.26.1.1: FAILED TimeoutError timed out (uid 0)
```

Observed: separate bridges are separate L2 segments, so an on-link route or a claimed address in Y
only sends ARP into X's bridge, where nobody answers for Y. Through X's gateway (the host), Docker's
isolation rules drop forwarding between bridges (both backends), and an isolated Y has no route on the
host at all.

## Verdict

**Confirmed** on Engine 28.0.4 (iptables) and 29.10.2 (iptables, nftables), for plain, internal and
isolated pairs and the mixed pairs.

## Limits

- Stand-in host namespaces on this sandbox's kernel, without `br_netfilter` (see [029](../029-icc-off-egress/README.md)).
  Inference: `br_netfilter` adds filtering to bridged frames and cannot add a path between bridges.
- A container that is on **both** X and Y is another case: it reaches Y, and a multi-homed **service**
  is reachable at its Y address from X ([027](../027-ingress-names-network/README.md), N2). That is
  why C4 exists.
- Published ports (`-p`) and host networking were not part of this. Both bypass network membership by
  design (findings/02), and C2 rules them out.
- No raw-socket tricks beyond NET_ADMIN routes and addresses (no ARP spoofing across bridges, which
  cannot cross an L2 boundary).

## Implications

C3's basis holds: membership of a network is what grants reach, on both firewall backends, even for a
client with `NET_ADMIN` (vpn's `tun`, the `net_admin` feature). The weak point is never a lone
client. It is a service that sits on several networks (027, 028).
