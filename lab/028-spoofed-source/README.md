---
tests: [ASM-28]
verdict: refuted
---

# 028: a client with a spoofed source address completes connections to a per-device listener on isolated networks

## Assumption

> **[NET]** A client with `NET_ADMIN` that is only on network X and gives itself an address in network Y's subnet cannot complete a TCP connection to a service on X and Y at its Y address.

Source: [ASM-28](../../research/assumptions.md), page
[research/compose-stack/findings/03-identity.md](../../research/compose-stack/findings/03-identity.md)
(condition C4: "one `SO_BINDTODEVICE` listener per interface, **or the peer address's subnet**").

## Hypothesis

The service answers a SYN from a Y-subnet source through its Y interface, where the client is not, so
the handshake never completes (as N1/N2 found once on plain networks). That holds for Y plain and
isolated internal, for the listener rule C4 recommends (one `SO_BINDTODEVICE` listener per interface)
and a plain `0.0.0.0` listener, whether the claimed address is unused, Y's gateway, or a live member
of Y. It holds on Engine 28.0.4 (iptables) and 29.10.2 (iptables, nftables). It fails if any such
connection completes.

## Criteria

- Confirmed: every spoofed attempt FAILED, on all daemons, both kinds, both listener types.
- Refuted: any spoofed attempt CONNECTED.
- Inconclusive: the stand-ins cannot run.

## Timebox

30 minutes. Used: about 45 (the trace and the rp_filter variant were added after the first result).

## Setup and versions

As [025](../025-isolated-host-out/README.md#setup-and-versions) (stand-in hosts, Engine 28.0.4 and
29.10.2, `python:3.12-alpine@sha256:3ed2b2d6…`). Per kind (plain: X 10.28.1.0/24, Y 10.28.2.0/24;
isolated internal: X 10.28.11.0/24, Y 10.28.12.0/24):

- `svc-<kind>`: on X and Y, uid 1000, `--cap-drop ALL`, [srv_dev.py](srv_dev.py): per-device listeners
  on port 8000 and one plain listener on 8001 (as [027](../027-ingress-names-network/README.md)).
  Its `rp_filter` is Docker's default, 2 (loose).
- `svcrp-<kind>`: the same with `--sysctl net.ipv4.conf.all.rp_filter=1 --sysctl
  net.ipv4.conf.default.rp_filter=1` (strict reverse-path filtering). That is a namespaced sysctl
  Docker sets at creation; it needs no capability in the container.
- `member-<kind>`: a live member of Y, whose address the spoofer also claims.
- The spoofer: a fresh container only on X with `--cap-add NET_ADMIN`, `ip addr add <claimed>/24 dev
  eth0`, then [cli.py](cli.py) with its source bound to the claimed address (`SRC=`), aimed at the
  service's Y address and at its X address.
- A last section traces packets (`tcpdump` in the service's namespace) on Engine 29.10.2/iptables, and
  asks the kernel for the reply's route (`ip route get <spoofed> oif eth0`).

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 8 minutes; writes [results/run.log](results/run.log)).

## Results

Raw: [results/run.log](results/run.log). 90 spoofed attempts. Engine 29.10.2, nftables (the other two
daemons gave the same lines):

```text
[plain] service X=10.28.1.2 Y=10.28.2.2, Y member=10.28.2.4; service rp_filter all/default: 2 2
  C@X+NET_ADMIN as 10.28.2.200 -> Y addr 10.28.2.2 (per-device): FAILED TimeoutError timed out (uid 0)
  C@X+NET_ADMIN as 10.28.2.1 -> Y addr 10.28.2.2 (per-device): FAILED TimeoutError timed out (uid 0)
  C@X+NET_ADMIN as 10.28.2.4 -> Y addr 10.28.2.2 (plain     ): FAILED TimeoutError timed out (uid 0)
[isolated] service X=10.28.11.1 Y=10.28.12.1, Y member=10.28.12.3; service rp_filter all/default: 2 2
  C@X+NET_ADMIN as 10.28.12.200 -> Y addr 10.28.12.1 (per-device): CONNECTED listener=%eth0 local=10.28.12.1 peer=10.28.12.200 (uid 0)
  C@X+NET_ADMIN as 10.28.12.200 -> X addr 10.28.11.1 (per-device): CONNECTED listener=%eth0 local=10.28.11.1 peer=10.28.12.200 (uid 0)
  C@X+NET_ADMIN as 10.28.12.200 -> Y addr 10.28.12.1 (plain     ): FAILED TimeoutError timed out (uid 0)
  C@X+NET_ADMIN as 10.28.12.3 -> Y addr 10.28.12.1 (per-device): CONNECTED listener=%eth0 local=10.28.12.1 peer=10.28.12.3 (uid 0)
  -- service with strict rp_filter (all=1), per-device listeners, X=10.28.11.2 Y=10.28.12.2
  C@X+NET_ADMIN as 10.28.12.200 -> Y addr 10.28.12.2 (per-device, strict rp): FAILED TimeoutError timed out (uid 0)
  C@X+NET_ADMIN as 10.28.12.3 -> X addr 10.28.11.2 (per-device, strict rp): FAILED TimeoutError timed out (uid 0)
  C@X honest -> X addr (strict rp)    : CONNECTED listener=%eth0 local=10.28.11.2 peer=10.28.11.3 (uid 0)
  C@Y honest -> Y addr (strict rp)    : CONNECTED listener=%eth1 local=10.28.12.2 peer=10.28.12.4 (uid 0)
  C@X+NET_ADMIN route -> Y addr (strict rp): CONNECTED listener=%eth0 local=10.28.12.2 peer=10.28.11.3 (uid 0)
```

The trace (Engine 29.10.2, iptables; tcpdump options cut to `…`):

```text
[plain] service routes: default via 10.28.1.1 dev eth0 ;10.28.1.0/24 dev eth0 proto kernel scope link src 10.28.1.2 ;10.28.2.0/24 dev eth1 proto kernel scope link src 10.28.2.2 ;
  client: FAILED TimeoutError timed out (uid 0)
  18:08:45.973864 eth0 In IP 10.28.2.200.34649 > 10.28.2.2.8000: Flags [S], …
  18:08:45.973890 eth0 Out IP 10.28.2.2.8000 > 10.28.2.200.34649: Flags [S.], …
  18:08:46.978651 eth0 Out IP 10.28.2.2.8000 > 10.28.2.200.34649: Flags [S.], …
  service's route for the reply when bound to eth0: 10.28.2.200 via 10.28.1.1 dev eth0 src 10.28.1.2 uid 0
[isolated] service routes: 10.28.11.0/24 dev eth0 proto kernel scope link src 10.28.11.1 ;10.28.12.0/24 dev eth1 proto kernel scope link src 10.28.12.1 ;
  client: CONNECTED listener=%eth0 local=10.28.12.1 peer=10.28.12.200 (uid 0)
  18:08:58.288048 eth0 In IP 10.28.12.200.41481 > 10.28.12.1.8000: Flags [S], …
  18:08:58.288070 eth0 Out IP 10.28.12.1.8000 > 10.28.12.200.41481: Flags [S.], …
  18:08:58.288088 eth0 In IP 10.28.12.200.41481 > 10.28.12.1.8000: Flags [.], ack 1, …
  service's route for the reply when bound to eth0: 10.28.12.200 dev eth0 src 10.28.11.1 uid 0
```

Observed:

- Plain networks: every spoofed attempt failed, with both listener types.
- **Isolated internal networks, per-device listener: every spoofed attempt connected** (12 of 12 over
  the three daemons). That covers an unused Y address and a live Y member's address, aimed at the
  service's Y or X address.
- A plain listener refused them all.
- The trace shows why. A socket accepted on a listener bound to `eth0` stays bound to `eth0`, so its
  replies leave through `eth0`. On a plain network, `eth0` has a default route via the host's gateway,
  so the SYN-ACK goes to the host and is lost. An isolated network has **no default route**, so the
  kernel treats the destination as on-link on the bound device (`10.28.12.200 dev eth0`), and the
  SYN-ACK reaches the spoofer on X.
- Even then the connection arrived on `%eth0`, **X's listener**. The ingress device named the right
  network, and the **peer address named the wrong one** (Y's subnet).
- With strict `rp_filter` on the service, all 30 spoofed attempts failed on every daemon and both kinds.
  Honest clients on X and Y, and the routed (not spoofed) client of 027, still connected.
- The live Y member still reached the service after the spoofing, on all six daemon × kind blocks.

## Verdict

**Refuted** on Engine 28.0.4 (iptables) and 29.10.2 (iptables and nftables): on isolated internal
networks, which C1 requires for every listener, a `NET_ADMIN` client on X **completes** a connection
from an address in Y's subnet to a service whose listeners follow C4's rule (`SO_BINDTODEVICE` per
interface).

## Limits

- Stand-in host namespaces, kernel 6.8.0. The on-link fallback for device-bound sockets without a
  matching route is long-standing kernel behaviour. Inference: other kernels behave the same.
- Only TCP. Only a client with `NET_ADMIN` (vpn's `tun`, the `net_admin` feature); without it, a
  container cannot add an address.
- Strict `rp_filter` was set at container creation for `all` and `default`. The kernel uses the
  maximum of `all` and the interface's value, so interfaces connected later are strict too.

## Implications

- **C4 must drop "or the peer address's subnet".** On isolated networks with per-device listeners, the
  peer address is whatever a `NET_ADMIN` client claims. The **ingress device** still names the
  caller's network correctly, as here and in 027.
- **No network identity is lost** if a service decides by the ingress device alone. The spoofed
  connection is X's client acting as X's principal, with a lying peer address.
- Defence in depth, both cheap: (1) run every service with `net.ipv4.conf.all.rp_filter=1` (a compose
  `sysctls:` entry, no capability), which drops such packets before any listener sees them; (2) on X's
  listener, refuse a peer outside X's subnet, and log it.
- The "networks only" verdict survives with C4 restated as "by ingress device only". ASM-27 holds.
