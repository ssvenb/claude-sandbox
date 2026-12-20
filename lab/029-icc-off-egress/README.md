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
(c) The alternative: a root-owned nftables **bridge-family** table that drops frames forwarded from one
port of the egress bridge to another, with no `br_netfilter`. Does it keep the members apart and their
outbound path open?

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
  10.29.0.0/24`. Two containers `ca`, `cb` run [srv.py](srv.py) on port 8000.
- **"The internet"**: containers of this sandbox's Docker have no internet at all (`docker run … cli.py
  1.1.1.1` with port 443 timed out; only the sandbox's own processes get out). The stand-in for an address on the
  internet is a server container `st029-inet` on the sandbox's own Docker, **outside** every stand-in
  host, reached through the stand-in host's forwarding and masquerading. That is the same path real
  outbound traffic takes.
- (c)'s table:
  ```
  table bridge cs_egress_icc {
    chain forward { type filter hook forward priority 0; policy accept;
      meta ibrname "br-egress" counter drop } }
  ```
  Frames bridged between two ports of `br-egress` go through the bridge's `forward` hook. Frames to
  the host (the gateway, then routed out) go through `input`, not `forward`.

## How to run

- Here: `./run.sh` (needs Docker that can run `--privileged`; about 2 minutes; writes [results/run.log](results/run.log)).
- **To decide it on a real host** ([host-run.sh](host-run.sh)): as root, on a host with Docker Engine ≥ 28:
  ```sh
  sudo modprobe br_netfilter          # what install-host.sh would require
  cd lab/029-icc-off-egress && sudo ./host-run.sh
  # optional: INET=<ip> INET_PORT=<port> to aim at another internet address than 1.1.1.1:443
  ```
  It writes `results/host-run.log` and prints the rule for the verdict: CONFIRMED if both `b -> a` and
  `a -> b` FAILED and both internet lines CONNECTED. It makes network `cs-lab029-egress`
  (10.229.0.0/24) and two containers, and removes them. The script was checked inside a stand-in host,
  where it stopped at Docker's refusal as expected. With the check overridden there, it ran through and
  printed the ICC-on result of (b).

## Results

Raw: [results/run.log](results/run.log). On every daemon (28.0.4 iptables; 29.10.2 iptables and nftables):

```text
  create with enable_icc=false: Error response from daemon: cannot restrict inter-container communication or run without the userland proxy: stat /proc/sys/net/bridge/bridge-nf-call-iptables: no such file or directory: set environment variable DOCKER_IGNORE_BR_NETFILTER_ERROR=1 to ignore
  created with DOCKER_IGNORE_BR_NETFILTER_ERROR=1: map[com.docker.network.bridge.enable_icc:false com.docker.network.bridge.name:br-egress]
  [icc=false, no br_netfilter] b -> a (10.29.0.2): CONNECTED listener=0.0.0.0%- local=10.29.0.2 peer=10.29.0.3 (uid 0)
  [icc=false, no br_netfilter] a -> b (10.29.0.3): CONNECTED listener=0.0.0.0%- local=10.29.0.3 peer=10.29.0.2 (uid 0)
  [icc=false, no br_netfilter] a -> internet 172.17.0.4:8000: CONNECTED listener=0.0.0.0%- local=172.17.0.4 peer=172.17.0.3 (uid 0)
  [icc=false + nft bridge table] b -> a (10.29.0.2): FAILED TimeoutError timed out (uid 0)
  [icc=false + nft bridge table] a -> b (10.29.0.3): FAILED TimeoutError timed out (uid 0)
  [icc=false + nft bridge table] a -> internet 172.17.0.4:8000: CONNECTED listener=0.0.0.0%- local=172.17.0.4 peer=172.17.0.3 (uid 0)
  [icc=false + nft bridge table] b -> internet 172.17.0.4:8000: CONNECTED listener=0.0.0.0%- local=172.17.0.4 peer=172.17.0.3 (uid 0)
  counter after: 		meta ibrname "br-egress" counter packets 6 bytes 360 drop
```

Observed:

- (a) Without `br_netfilter`, every daemon and both backends **refuse** `enable_icc=false`. The failure is
  loud, not silent.
- (b) Overridden, Docker records the option, but **ICC is on**: the containers connect to each other.
  The override must never be used.
- (c) Root's bridge table keeps the two apart while both still reach the outside stand-in. It needs no
  `br_netfilter`, on both of Docker's backends.

## Verdict

**Inconclusive**: the assumption is about a host with `br_netfilter`, which this sandbox cannot load.
`host-run.sh` decides it on a real host.

## Limits

- No `br_netfilter`, no real internet from containers (an outside stand-in instead), stand-in host namespaces.
- (c) was tried for TCP over IPv4 only, with one table. It drops every bridged frame between ports,
  ARP and broadcasts included. That is what an egress network of mutually untrusted members wants, but
  it is not Docker's own `enable_icc=false`, and it has not run on a real host.

## Implications

- install-host.sh must check `br_netfilter` (as findings/02 says), and the broker must never set
  `DOCKER_IGNORE_BR_NETFILTER_ERROR`. Without the module, Docker refuses, so the stack fails closed.
- If loading `br_netfilter` is unwanted (it sends all bridged traffic through iptables host-wide), root's
  own nftables bridge table is a working alternative for C6's first half. It can sit beside ASM-38's
  output rule in the same root-owned file.
