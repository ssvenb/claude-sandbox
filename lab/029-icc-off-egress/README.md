---
tests: [ASM-29]
verdict: inconclusive
---

# 029: inter-container communication off on an egress network (needs br_netfilter, which this sandbox lacks)

## Assumption

> **[NET]** On a host with `br_netfilter` loaded, two containers on a user-defined bridge network created with `com.docker.network.bridge.enable_icc=false` cannot open a TCP connection to each other, and each can open one to an address on the internet.

Source: [ASM-29](../../research/assumptions.md), page
[research/compose-stack/findings/02-networks.md](../../research/compose-stack/findings/02-networks.md)
(condition C6 in [findings/03](../../research/compose-stack/findings/03-identity.md#can-the-users-condition-be-met)).

## Hypothesis

With `br_netfilter` loaded, Docker accepts `enable_icc=false`. Two containers on that network time out
connecting to each other, and each connects to an internet address. It fails if they connect to each
other, or if either cannot reach the internet.

Asked as well, because this sandbox cannot load `br_netfilter`:
(a) Does Docker refuse the option without the module, on Engine 28.0.4 and 29.10.2 and on both backends?
(b) If the check is overridden (`DOCKER_IGNORE_BR_NETFILTER_ERROR=1`), is ICC then really off? This
is the losing case: expected not.
(c) The alternative, on the network Docker makes without `br_netfilter` (no `enable_icc=false`, no
override, so ICC **on**): a root-owned nftables **bridge-family** table that drops frames forwarded
from one port of the egress bridge to another. Does it keep the members apart, also against a member
with `NET_ADMIN` that routes to its peer via the gateway (a hairpin through the host, which the bridge
hook does not see), and keep their outbound path open?
(d) The same plus a root-owned **inet `forward`** rule that drops what the host routes from the egress
bridge back into it.

## Criteria

- Confirmed: on a host with `br_netfilter`, both cross-container connections FAILED and both internet
  connections CONNECTED.
- Refuted: either cross-container connection CONNECTED, or the internet is lost.
- Inconclusive: `br_netfilter` is not available to load. **That is the case here.**

## Timebox

30 minutes. Used: about 30.

## Setup and versions

- This sandbox: kernel 6.8.0-136-generic, no `br_netfilter` loaded (`/proc/sys/net/bridge` is absent;
  `/proc/modules` lists `bridge` but not `br_netfilter`), and no way to load a module from a user
  namespace (`modprobe` fails).
- Stand-in hosts as in [025](../025-isolated-host-out/README.md#setup-and-versions): Engine 28.0.4
  (iptables), 29.10.2 (iptables, nftables), `python:3.12-alpine@sha256:3ed2b2d6…`. The egress network:
  `-o com.docker.network.bridge.enable_icc=false -o com.docker.network.bridge.name=br-egress --subnet
  10.29.0.0/24` in (1) and (2); the same without `enable_icc=false` in (3) and (4). Two containers `ca`,
  `cb` run [srv.py](srv.py) on port 8000. A third, `cn`, has `--cap-add NET_ADMIN` and probes with
  `ip route replace <ca>/32 via 10.29.0.1` (the gateway) before connecting to `ca`.
- **"The internet"**: containers of this sandbox's Docker have no internet at all (`docker run … cli.py
  1.1.1.1` with port 443 timed out; only the sandbox's own processes get out). The stand-in for an address on the
  internet is a server container `st029-inet` on the sandbox's own Docker, **outside** every stand-in
  host, reached through the stand-in host's forwarding and masquerading. That is the same path real
  outbound traffic takes.
- (c)'s table, [egress-bridge.nft](egress-bridge.nft): `table bridge cs_egress_icc`, a `forward` chain
  with `meta ibrname "br-egress" counter drop`. Frames bridged between two ports of `br-egress` go
  through the bridge's `forward` hook. Frames to the host (the gateway, then routed out) go through
  `input`, not `forward`.
- (d)'s table, [egress-forward.nft](egress-forward.nft): `table inet cs_egress_fwd`, a `forward` chain
  with `iifname "br-egress" oifname "br-egress" counter drop`. That is traffic the host routes from the
  bridge back into it; traffic to the internet leaves by another interface.

## How to run

- Here: `./run.sh` (needs Docker that can run `--privileged`; about 2 minutes; writes [results/run.log](results/run.log)).
- **To decide it on a real host** ([host-run.sh](host-run.sh)): as root, on a host with Docker Engine ≥ 28:
  ```sh
  sudo modprobe br_netfilter          # what install-host.sh would require
  cd lab/029-icc-off-egress && sudo ./host-run.sh
  # optional: INET=<ip> INET_PORT=<port> to aim at another internet address than 1.1.1.1:443
  ```
  It writes `results/host-run.log` and prints the rule for the verdict: CONFIRMED if `b -> a`, `a -> b` and
  the `NET_ADMIN` member's hairpin via the gateway FAILED and both internet lines CONNECTED. It makes network `cs-lab029-egress`
  (10.229.0.0/24) and three containers (one with `NET_ADMIN`), and removes them. The script was checked inside a stand-in host,
  where it stopped at Docker's refusal as expected. With the check overridden there, it ran through and
  printed the ICC-on result of (2) for the direct connections.

## Results

Raw: [results/run.log](results/run.log). Engine 29.10.2, nftables (28.0.4 and 29.10.2/iptables gave the
same results; the internet stand-in was 172.17.0.2:8000):

```text
(1) create with enable_icc=false: Error response from daemon: cannot restrict inter-container communication or run without the userland proxy: stat /proc/sys/net/bridge/bridge-nf-call-iptables: no such file or directory: set environment variable DOCKER_IGNORE_BR_NETFILTER_ERROR=1 to ignore
(2) created with DOCKER_IGNORE_BR_NETFILTER_ERROR=1: map[com.docker.network.bridge.enable_icc:false com.docker.network.bridge.name:br-egress]
  [(2) icc=false, override, no br_netfilter] b -> a (10.29.0.2): CONNECTED listener=0.0.0.0%- local=10.29.0.2 peer=10.29.0.3 (uid 0)
  [(2) icc=false, override, no br_netfilter] NET_ADMIN member, route 10.29.0.2/32 via gateway 10.29.0.1 -> a: FAILED TimeoutError timed out (uid 0)
(3) plain network (ICC on), no root table:
  [(3a) ICC on, no table] b -> a (10.29.0.2): CONNECTED listener=0.0.0.0%- local=10.29.0.2 peer=10.29.0.3 (uid 0)
  [(3a) ICC on, no table] NET_ADMIN member, route 10.29.0.2/32 via gateway 10.29.0.1 -> a: CONNECTED listener=0.0.0.0%- local=10.29.0.2 peer=10.29.0.4 (uid 0)
  [(3b) ICC on + bridge table] b -> a (10.29.0.2): FAILED TimeoutError timed out (uid 0)
  [(3b) ICC on + bridge table] a -> b (10.29.0.3): FAILED TimeoutError timed out (uid 0)
  [(3b) ICC on + bridge table] NET_ADMIN member, route 10.29.0.2/32 via gateway 10.29.0.1 -> a: FAILED TimeoutError timed out (uid 0)
  [(3b) ICC on + bridge table] a -> internet 172.17.0.2:8000: CONNECTED listener=0.0.0.0%- local=172.17.0.2 peer=172.17.0.3 (uid 0)
  [(4) ICC on + bridge table + forward table] b -> a (10.29.0.2): FAILED TimeoutError timed out (uid 0)
  [(4) ICC on + bridge table + forward table] NET_ADMIN member, route 10.29.0.2/32 via gateway 10.29.0.1 -> a: FAILED TimeoutError timed out (uid 0)
  [(4) ICC on + bridge table + forward table] a -> internet 172.17.0.2:8000: CONNECTED listener=0.0.0.0%- local=172.17.0.2 peer=172.17.0.3 (uid 0)
  [(4) ICC on + bridge table + forward table] b -> internet 172.17.0.2:8000: CONNECTED listener=0.0.0.0%- local=172.17.0.2 peer=172.17.0.3 (uid 0)
    counters: meta ibrname "br-egress" counter packets 18 bytes 1080 drop; iifname "br-egress" oifname "br-egress" counter packets 3 bytes 180 drop;
```

Observed, on every daemon (28.0.4 iptables; 29.10.2 iptables and nftables):

- (1) Without `br_netfilter`, every daemon and both backends **refuse** `enable_icc=false`. The failure is
  loud, not silent.
- (2) Overridden, Docker records the option, but **ICC is on** for bridged traffic: the containers
  connect to each other directly. Only the routed hairpin is dropped (Docker's own ICC rule, which sees
  routed traffic without `br_netfilter`). The override must never be used.
- (3a) On the network Docker makes without the option, ICC is on: the members connect directly, and a
  `NET_ADMIN` member also connects through the hairpin via the gateway.
- (3b) Root's bridge table stops the direct connections and keeps the outbound path. The hairpin failed
  too, but **not because the table saw it**: the SYN is routed by the host, which the bridge `forward`
  hook does not see, and the victim's answer goes straight back on-link, bridged port to port, where
  the table drops it. A member that made the answer come back routed would not be stopped by this
  table alone (inference, not tried).
- (4) With root's inet `forward` rule as well, the routed hairpin is dropped by the host itself (its
  counter: 3 packets, the SYN and its retries). The members stay apart and both still reach the
  outside stand-in.

## Verdict

**Inconclusive**: the assumption is about a host with `br_netfilter`, which this sandbox cannot load.
`host-run.sh` decides it on a real host.

## Limits

- No `br_netfilter`, no real internet from containers (an outside stand-in instead), stand-in host namespaces.
- (3) and (4) were tried for TCP over IPv4 only, with one `NET_ADMIN` hairpin probe. The bridge table
  drops every bridged frame between ports, ARP and broadcasts included, which is what an egress network
  of mutually untrusted members wants. They are not Docker's own `enable_icc=false`, and they have not
  run on a real host.

## Implications

- install-host.sh must check `br_netfilter` (as findings/02 says), and the broker must never set
  `DOCKER_IGNORE_BR_NETFILTER_ERROR`. Without the module, Docker refuses, so the stack fails closed.
- If loading `br_netfilter` is unwanted (it sends all bridged traffic through iptables host-wide), C6's
  first half can come from root's own nftables instead: on the egress network as Docker makes it (ICC
  on), **both** tables, the bridge table (port to port) **and** the inet `forward` rule (the routed
  hairpin). The bridge table alone stopped the hairpin here only by dropping the bridged answer. These
  can sit beside ASM-38's output rule in the same root-owned file. They are shown in stand-ins only.
