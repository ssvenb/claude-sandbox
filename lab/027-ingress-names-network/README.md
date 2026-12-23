---
tests: [ASM-27]
verdict: confirmed
---

# 027: the ingress device names the caller's network; the local address does not

## Assumption

> **[NET]** A service container on networks X and Y, run as an unprivileged uid with `--cap-drop ALL`, holding one TCP listener per interface bound with `SO_BINDTODEVICE`, receives every connection from a client that is only on X on X's listener with a peer address in X's subnet, also when the client has `NET_ADMIN` and connects to the service's Y address; the connection's local address then names Y.

Source: [ASM-27](../../research/assumptions.md), page
[research/compose-stack/findings/03-identity.md](../../research/compose-stack/findings/03-identity.md) (condition C4).

## Hypothesis

A service on three networks (X, Y, Z), uid 1000 with no capabilities, binds one listener per
interface with `SO_BINDTODEVICE`. A client only on X connects to the X address, and, with `NET_ADMIN`
and an on-link route, to the Y and the Z address. Every connection lands on X's listener with a peer
in X's subnet. When the client aims at Y, the local address is Y's. The losing alternative, one plain
`0.0.0.0` listener, can tell the network only by local address and gets it wrong. For plain and
isolated internal networks, on Engine 28.0.4 (iptables) and 29.10.2 (iptables, nftables). It fails if
a connection from X arrives on another listener, if the peer is outside X's subnet, or if the bind
needs a capability.

## Criteria

- Confirmed: the service binds per device with `CapEff: 0`, and every probe from X arrives on X's
  device with a peer in X's subnet, on all daemons and both network kinds.
- Refuted: any probe from X arrives on Y's or Z's listener, or the peer is not in X's subnet.
- Inconclusive: the stand-ins cannot run.

## Timebox

25 minutes. Used: about 15.

## Setup and versions

As [025](../025-isolated-host-out/README.md#setup-and-versions) (stand-in hosts, Engine 28.0.4 and
29.10.2, `python:3.12-alpine@sha256:3ed2b2d6…`). [srv_dev.py](srv_dev.py) enumerates the interfaces
(`socket.if_nameindex()`), binds `0.0.0.0:8000` with `SO_BINDTODEVICE` on each, and one plain listener on
`0.0.0.0:8001`. It answers with the listener's device, the connection's local address and the peer. The
service runs `--user 1000 --cap-drop ALL`. It is restarted once after its three networks are connected,
so that all interfaces exist when it starts (a service in the design reads the map at start and on each
connect, findings/03). Networks: plain `10.27.1-3.0/24`, isolated internal `10.27.4/8/12.0/24`.

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 2 minutes; writes [results/run.log](results/run.log)).

## Results

Raw: [results/run.log](results/run.log). Engine 29.10.2, nftables, isolated networks. The other five
(daemon × kind) blocks are the same in shape:

```text
[isolated] service: ready uid 1000 devices ['eth0', 'eth1', 'eth2']; uid/caps: 1000 CapEff:	0000000000000000
  interfaces: eth0=10.27.4.1/24 eth1=10.27.8.1/24 eth2=10.27.12.1/24
  -- per-device listeners, client only on isolated-x (10.27.4.1 is the service's X address)
  C@X -> X addr                       : CONNECTED listener=%eth0 local=10.27.4.1 peer=10.27.4.2 (uid 0)
  C@X+NET_ADMIN route -> Y addr 10.27.8.1 : CONNECTED listener=%eth0 local=10.27.8.1 peer=10.27.4.2 (uid 0)
  C@X+NET_ADMIN route -> Z addr 10.27.12.1 : CONNECTED listener=%eth0 local=10.27.12.1 peer=10.27.4.2 (uid 0)
  -- plain 0.0.0.0 listener (losing alternative), client only on isolated-x (10.27.4.1 is the service's X address)
  C@X -> X addr                       : CONNECTED listener=%- local=10.27.4.1 peer=10.27.4.2 (uid 0)
  C@X+NET_ADMIN route -> Y addr 10.27.8.1 : CONNECTED listener=%- local=10.27.8.1 peer=10.27.4.2 (uid 0)
  C@X+NET_ADMIN route -> Z addr 10.27.12.1 : CONNECTED listener=%- local=10.27.12.1 peer=10.27.4.2 (uid 0)
  C@Y -> Y addr (control)             : CONNECTED listener=%eth1 local=10.27.8.1 peer=10.27.8.2 (uid 0)
```

Observed, on all three daemons and both kinds:

- An unprivileged service (`CapEff: 0`) binds per device.
- Every connection from X arrived on `eth0` (X's device), with the peer in X's subnet, also when it
  was aimed at the Y or Z address.
- The local address named Y or Z then. A service that judged by the local address would have taken an
  X client for Y's or Z's principal, as N2 found.
- A real Y client arrived on `eth1`.

## Verdict

**Confirmed** on Engine 28.0.4 (iptables) and 29.10.2 (iptables, nftables), on plain and isolated
internal networks. That covers the client's honest source address. A client that also **forges** its
source address is [028](../028-spoofed-source/README.md): there the device still names X, but the peer
address does not.

## Limits

- Stand-in host namespaces, kernel 6.8.0 (unprivileged `SO_BINDTODEVICE` needs Linux ≥ 5.7).
- Interface names follow connection order and change across restarts (N2). Here the map was read from
  the service's own interfaces at start. A real service must map device → network by its addresses or
  MAC on each start, and on each connect for networks joined later (ASM-32 reconnects them).
- One client per probe. Several principals sharing one network are one principal by design (C3).

## Implications

C4's first form holds: **tell the caller by the ingress device** (one `SO_BINDTODEVICE` listener per
interface), never by the local address. The peer address held here only because this client used its
own address. 028 shows it must not be relied on.
