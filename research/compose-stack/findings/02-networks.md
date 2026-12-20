**Feasibility:** open

# 2. Docker networks: what they isolate, and at what limits

Sources: the Docker documentation and moby's source, accessed 2026-12-20 (see
[../sources.md](../sources.md)), and this research's experiments
[N1–N5](../experiments/n1-networks.md) (Docker 29.10.2, a nested sandbox). The PoC engineer's
lab/025..038 (stand-in hosts, Engines 28.0.4 and 29.10.2, both firewall backends) are folded in
below, 2026-12-20; summary in [../results.md](../results.md).

## Created, connected and removed on demand

- **Fact**: "Containers can be attached and detached from user-defined networks on the fly"
  (bridge driver page). Docker's Engine API has `POST /networks/create`, `POST
  /networks/{id}/connect`, `/disconnect` and `DELETE /networks/{id}`, the same operations the
  `docker network` commands use.
- **Fact** ([N5](../experiments/n1-networks.md#n5-how-many-networks-and-how-fast)): about 0.07–0.10 s
  each for create, connect, disconnect and remove, at 10–60 networks.
- **Fact** ([lab/031](../../../lab/031-network-scale/README.md), ASM-31 `doable`): 300 isolated `/28`
  networks with the default pools untouched, one container on 150 of them answering on each. Medians
  0.06 s create, 0.14–0.16 s connect, 0.05–0.06 s disconnect, 0.05–0.08 s remove; the slowest single
  op 0.342 s (a connect on Engine 28.0.4). Connect grows with the networks a container is already on
  (28.0.4: 0.125 → 0.181 s median from the first to the last tenth), flat on 29.10.2 iptables. Full
  table in [../results.md](../results.md#scale-and-timing-031).
- **Fact**: the **default address pools** are 172.17/16, 172.18/16, 172.19/16, 172.20/14,
  172.24/14 and 172.28/14, each split into /16s, plus 192.168/16 split into /20s
  (`daemon/libnetwork/ipamutils/utils.go`, moby master). That is 15 + 16 = **31 networks per
  daemon**, `docker0` included. N5 hit "all predefined address pools have been fully subnetted"
  at the 26th new network.
- **Fact**: the pools can be changed with `default-address-pools` in `/etc/docker/daemon.json`
  (dockerd reference, which gives a /16 split into /24s as its example). That needs root and a
  daemon restart (inference from the page's list of reloadable options, which does not name it).
  A network may also be created with an **explicit subnet**, which uses no pool. N5 created 60
  `/28` networks that way.
- **Fact**: "bridge networks become unstable and inter-container communications may break when
  1000 containers or more connect" to one network (bridge driver page, citing moby/moby#44973).
  Nothing documents a limit on the number of networks one container joins.

**Inference** (medium-high): a per-run design with 3 networks per run exhausts the default pools
at about 8–10 concurrent runs. Two ways out, both root's:

1. The broker allocates each network an explicit `/28` from a range in its own root-owned
   configuration (say `10.213.0.0/16`, 4096 networks). Nothing changes in `daemon.json`.
2. install-host.sh sets `default-address-pools` (say `10.213.0.0/16` in `/28`s) and restarts
   Docker.

(1) keeps Docker's global configuration untouched and lets the broker check the range. Both must
avoid the user's LAN and VPN ranges, which the vpn plugin's split routes may add.

## What a network isolates by default

| Who | Reaches a container on a user-defined network X | Source |
|---|---|---|
| another container on X | **yes, every port** | Compose networks reference ("Each container for a service joins the default network and is both reachable by other containers on that network"); N1 |
| a container only on network Y | **no** ("containers connected to different bridge networks can only communicate with each other using published ports") | bridge driver page; N1 (timeout; "Network unreachable" from an internal network) |
| a container with `NET_ADMIN` only on Y, adding a route or claiming an address | **no** for a container only on X: plain, internal, isolated and mixed pairs, both backends, Engines 28.0.4 and 29.10.2. **Yes** for a container on X **and** Y, at its X address (weak host model) | N2; lab/026 (ASM-26, doable) |
| a process on the host, **any uid** | **yes** on a plain bridge and on `--internal` ("Allows unrestricted network access to containers in the network from the host"; "Unpublished container ports continue to be directly accessible from the Docker host via the container's IP address") | bridge driver page; Engine 28.0.0 release notes; N1 |
| a process on the host, on an `--internal` network with `gateway_mode_ipv4=isolated` | **no**: "No address is assigned to the bridge when the network is created with gateway mode `isolated`" (Engine ≥ 28.0.0). In stand-in hosts on 28.0.4 and 29.10.2 (both backends) uid 4242 timed out; **a real host is still to run** | port-publishing page; Engine 28 release notes; N1; lab/025 (ASM-25, inconclusive) |
| a remote host | **no** for unpublished ports since Engine 28.0.0 ("Direct routed access to container ports that are not exposed using `-p`/`--publish` is now blocked") | Engine 28 release notes |
| two containers on the **default `bridge`** | **yes**: `icc` defaults to true | dockerd reference; [N3](../experiments/n1-networks.md#n3-the-default-bridge-network-today) |

### Is `internal: true` enough?

**No** (lab/025 shows it again on all three stand-in daemons). `internal` only stops traffic between the network and the outside (Compose: "an
externally isolated network"). "An address is normally assigned to the bridge device in an
`internal` network", so "processes on the Docker host can access the network" (port-publishing
page): **other local users included** (N1: uid 4242 connected). The containers also reach the
host's services on that address, "(including services listening on "any" host address, `0.0.0.0`
or `::`)" (the same page). **`internal` with the isolated gateway mode is what keeps the host out**
(N1: timeout). Root can still enter any namespace, as root can open any 0700 socket today.

### Can the host's processes, other users included, reach container IPs?

**Yes, on every bridge network that has a gateway address**: plain, `--internal`, and the default
`bridge`. Today a 0700 directory keeps other users off a service's socket (SVC-12, POLL-23). In
a TCP design, a service listening on a plain or internal network would be open to every local
user. **Only isolated internal networks keep the 0700 property**, so every network a service
listens on must be one (ASM-25, still `inconclusive`: shown in stand-ins, a real host to run).

### Which engines make isolated networks (030)

**Fact** ([lab/030](../../../lab/030-api-version-isolated/README.md), ASM-30 `doable`): the broker's
`/v1.41` path makes the isolated network exactly as `/v1.48` on Engines 28.0.4 and 29.10.2; 29.10.2
still accepts `/v1.41` (its minimum is 1.40). **Engine 27.5.1 refuses** the option at every path with
400 "unknown gateway mode isolated": an older engine **fails closed**, never silently open. The
recorded `IPAM.Config[].Gateway` does **not** tell isolated from open (28.0.4 records none for an open
network either). **Inference** (high): the broker reads back `Internal: true`, `EnableIPv6: false` and
both gateway modes `isolated` in `Options`, and, being root on the host, checks that `br-<id[:12]>`
has no IPv4 address, before it answers. A future engine raising its minimum API above 1.41 would refuse
the broker's path outright, which is loud.

Today's agent containers are on the default `bridge`, so every local user already reaches their
unpublished ports (dev servers, `pass_port`), and the agent containers reach each other across runs
and users (N3). That is today's exposure, and the user's design can remove it (see
[../design.md](../design.md#networks)).

### Published ports and host networking

- A port published on `127.0.0.1` is reachable by "only the Docker host", meaning **every local
  user** (port-publishing page; it does not distinguish users). Since Engine 28.0.0, neighbouring
  hosts no longer reach it. This is how agent ports and demos are published today
  (`src/broker/sandbox_api.py:169`, DEV-59), and how the web UI listens (WEB-144, with no login:
  `drivers/web/main.py:18,87`).
- A container on **host networking** shares the host's network namespace. It reaches every
  non-isolated bridge as any host process does, and **no network membership limits it**.
  Published ports are discarded in host mode (docker-stack's
  [05-networking](../../docker-stack/findings/05-networking.md)). Under network-based access
  control, **no container of the stack may use host networking**. A′ needed it only because its
  web server relays to `127.0.0.1`-published ports. The design here relays over run networks
  instead ([06-web](06-web.md)).

### IPv6

The isolated mode is set **per address family**: `com.docker.network.bridge.gateway_mode_ipv4` and
`com.docker.network.bridge.gateway_mode_ipv6` (bridge driver and port-publishing pages). A network
with IPv6 on, whether by its own options or by a daemon's `default-network-opts`, gets an IPv6
gateway address on the host's bridge unless the IPv6 mode is isolated too. Host processes would then
reach its containers over IPv6. **Inference** (high): every network that must keep the host out sets
`EnableIPv6: false` explicitly (or both modes to `isolated`). ASM-37 checks it against a daemon
that turns IPv6 on by default. **Fact** ([lab/037](../../../lab/037-ipv6-default-on/README.md),
`inconclusive`): in stand-ins with `default-network-opts` turning IPv6 on, a network with only the
IPv4 mode isolated was **open over IPv6** (the losing case), and `EnableIPv6: false` or both modes
isolated left no way in. So both settings are needed whatever a real host shows, and the broker checks
`EnableIPv6` on read-back. A real, IPv6-routing host is still to run.

### Inter-container communication within one network

`com.docker.network.bridge.enable_icc=false` stops containers on one network from reaching each
other (bridge driver page). That lets one shared **egress** network give agent containers internet
access without letting them reach each other. N4 could not test it here: Docker refused it without
`br_netfilter`, a kernel module the host must load (ASM-29).

**Fact** ([lab/029](../../../lab/029-icc-off-egress/README.md), ASM-29 `inconclusive`: no
`br_netfilter` in the sandbox):

- Without `br_netfilter`, every daemon and both backends **refuse** `enable_icc=false`: the stack
  fails closed.
- With `DOCKER_IGNORE_BR_NETFILTER_ERROR=1`, Docker records the option, but the members **still
  connect** to each other directly. **install-host.sh must check `br_netfilter`, and the broker (and
  root's unit) must never set `DOCKER_IGNORE_BR_NETFILTER_ERROR`.**
- The alternative where loading `br_netfilter` is unwanted (it sends all bridged traffic through
  iptables host-wide): root's own nftables, on the egress network as Docker makes it (ICC on), with
  **both** a `bridge` table (port to port) **and** an inet `forward` rule (the routed hairpin through
  the gateway, which a `NET_ADMIN` member can force). Together they kept the members apart and their
  outbound traffic flowing, in stand-ins only. They can sit in the same root-owned file as ASM-38's
  output rule.

**It does not keep the host out.** An egress network cannot be internal, so the host has an address
on it, and "all ports of containers on bridge networks are accessible from the Docker host and other
containers" on that network (port-publishing page). N1 showed another uid connecting to a container
on a plain bridge. ICC off filters only container-to-container traffic. The agent's and the demo's
listeners are the agent's code and bind where they like, so a dev server on `0.0.0.0` is open to
every local user at its egress address. That is also true today on the default `bridge`.
**Inference** (medium-high): only the host's own firewall can close it. A root-owned nftables table
(written by install-host.sh, apart from Docker's chains) rejects *new* connections from the host's
processes (the `output` hook) to the egress subnet, and lets the containers' own connections and
their answers through (ASM-38).

**Fact** ([lab/038](../../../lab/038-egress-host-rule/README.md), ASM-38 `inconclusive`): in stand-ins,
the table refused TCP from uid 4242, uid 1000 and root at once (reset), the container kept its
outbound traffic, and the rule survived a `dockerd` restart. **A TCP-only rule left UDP open**: the
table needs a TCP reset line **and** a catch-all reject (as lab/038's `egress-host.nft`), and an
`ip6 daddr` rule if egress ever has IPv6. A real host's `systemctl restart docker`, and a firewall
manager that flushes the ruleset on reload (`nftables.service`, firewalld), are still to run: there the
table is installed by a unit ordered after them, and install-host.sh checks it. Ports must not be
published from egress containers (docker-proxy is a host process; the design relays over run networks
instead). Egress containers still reach host services on the gateway address, as on today's default
bridge; that direction is outside C6.

## Within one network: a network is one principal

Docker's default capabilities include `NET_RAW` ("Use RAW and PACKET sockets",
docs.docker.com/engine/containers/run/), and the broker can give agent containers `NET_ADMIN`
(`tun`, `net_admin`; `src/broker/sandbox_api.py:37-38`) or a runtime of their own (Sysbox, `:40`).
**Inference** (high): any member of a network may claim another member's address there (ARP), so
**members of one network cannot be told apart by address**. A design may only ever ask "which
network did this come from", never "which member".

## Assumptions to prove

Each is a row of [../../assumptions.md](../../assumptions.md). Rows marked **[NET]** are ones that
network-only access control rests on. Statuses from the PoC engineer's lab/025..038 (2026-12-20). The
four `inconclusive` rows need a real host; the commands are in
[../results.md](../results.md#the-real-host-runs-an-open-step-for-the-user).

- **ASM-25 [NET]**, `inconclusive` (lab/025): an isolated internal network keeps every host process out. [N1](../experiments/n1-networks.md) already settles it in the sandbox; lab/025 matched it in stand-in hosts on three daemons. A real host is to run.
- **ASM-26 [NET]**, `doable` (lab/026): containers on different networks cannot connect, on both firewall backends, even with `NET_ADMIN`. Shown on both backends, Engines 28.0.4 and 29.10.2.
- **ASM-29 [NET]**, `inconclusive` (lab/029): `enable_icc=false` isolates the members of an egress network from each other but not from the internet. Not run in the sandbox (N4, lab/029: no `br_netfilter`); a real host is to run.
- **ASM-30 [NET]**, `doable` (lab/030): the broker's Engine API version (`/v1.41`, `src/broker/sandbox_api.py:51`) creates a network with the isolated mode, or the broker must speak a newer one (the mode came with API 1.48, Engine 28.0.0). `/v1.41` works; Engine 27 refuses the mode (fails closed).
- **ASM-31**, `doable` (lab/031): scale: 300 broker-made `/28` networks, and one container on 150 of them, at under 0.5 s an operation. Slowest op 0.342 s.
- **ASM-37 [NET]**, `inconclusive` (lab/037): with IPv6 on by the daemon's defaults, a network made with `EnableIPv6: false` (or the isolated mode for IPv6 too) gives host processes no IPv6 way in. Matched in stand-ins (lab/037); an IPv6-routing real host is to run.
- **ASM-38 [NET]**, `inconclusive` (lab/038): a root-owned nftables rule on the host's `output` hook keeps host processes of any uid from opening connections to containers on the egress network, while those containers keep their internet access. Matched in stand-ins, also across a `dockerd` restart, with a catch-all line for UDP (lab/038); a real host and `systemctl restart docker` are to run.
