**Feasibility:** open

# 2. Docker networks: what they isolate, and at what limits

Sources: the Docker documentation and moby's source, accessed 2026-12-20 (see
[../sources.md](../sources.md)), and this research's experiments
[N1–N5](../experiments/n1-networks.md) (Docker 29.10.2, a nested sandbox).

## Created, connected and removed on demand

- **Fact**: "Containers can be attached and detached from user-defined networks on the fly"
  (bridge driver page). Docker's Engine API has `POST /networks/create`, `POST
  /networks/{id}/connect`, `/disconnect` and `DELETE /networks/{id}`, the same operations the
  `docker network` commands use.
- **Fact** ([N5](../experiments/n1-networks.md#n5-how-many-networks-and-how-fast)): about 0.07–0.10 s
  each for create, connect, disconnect and remove, at 10–60 networks.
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
| a container with `NET_ADMIN` only on Y, adding a route | **no** for a container only on X (inference from N1's isolation rules; not run). **Yes** for a container on X **and** Y, at its X address (weak host model) | N2 |
| a process on the host, **any uid** | **yes** on a plain bridge and on `--internal` ("Allows unrestricted network access to containers in the network from the host"; "Unpublished container ports continue to be directly accessible from the Docker host via the container's IP address") | bridge driver page; Engine 28.0.0 release notes; N1 |
| a process on the host, on an `--internal` network with `gateway_mode_ipv4=isolated` | **no**: "No address is assigned to the bridge when the network is created with gateway mode `isolated`" (Engine ≥ 28.0.0) | port-publishing page; Engine 28 release notes; N1 |
| a remote host | **no** for unpublished ports since Engine 28.0.0 ("Direct routed access to container ports that are not exposed using `-p`/`--publish` is now blocked") | Engine 28 release notes |
| two containers on the **default `bridge`** | **yes**: `icc` defaults to true | dockerd reference; [N3](../experiments/n1-networks.md#n3-the-default-bridge-network-today) |

### Is `internal: true` enough?

**No.** `internal` only stops traffic between the network and the outside (Compose: "an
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
listens on must be one (ASM-25).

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
that turns IPv6 on by default.

### Inter-container communication within one network

`com.docker.network.bridge.enable_icc=false` stops containers on one network from reaching each
other (bridge driver page). That lets one shared **egress** network give agent containers internet
access without letting them reach each other. N4 could not test it here: Docker refused it without
`br_netfilter`, a kernel module the host must load (ASM-29).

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

## Within one network: a network is one principal

Docker's default capabilities include `NET_RAW` ("Use RAW and PACKET sockets",
docs.docker.com/engine/containers/run/), and the broker can give agent containers `NET_ADMIN`
(`tun`, `net_admin`; `src/broker/sandbox_api.py:37-38`) or a runtime of their own (Sysbox, `:40`).
**Inference** (high): any member of a network may claim another member's address there (ARP), so
**members of one network cannot be told apart by address**. A design may only ever ask "which
network did this come from", never "which member".

## Assumptions to prove

Each is a row of [../../assumptions.md](../../assumptions.md). Rows marked **[NET]** are ones that
network-only access control rests on. N1–N5 ran in this research's nested sandbox, so every row
stays `untested` until a PoC engineer's `lab/` verdict decides it.

- **ASM-25 [NET]**: an isolated internal network keeps every host process out. [N1](../experiments/n1-networks.md) already settles it in the sandbox.
- **ASM-26 [NET]**: containers on different networks cannot connect, on both firewall backends, even with `NET_ADMIN`. N1 covers iptables and no `NET_ADMIN`.
- **ASM-29 [NET]**: `enable_icc=false` isolates the members of an egress network from each other but not from the internet. Not run (N4).
- **ASM-30 [NET]**: the broker's Engine API version (`/v1.41`, `src/broker/sandbox_api.py:51`) creates a network with the isolated mode, or the broker must speak a newer one (the mode came with API 1.48, Engine 28.0.0).
- **ASM-31**: scale: 300 broker-made `/28` networks, and one container on 150 of them, at under 0.5 s an operation. N5 covers 60 and 10.
- **ASM-37 [NET]**: with IPv6 on by the daemon's defaults, a network made with `EnableIPv6: false` (or the isolated mode for IPv6 too) gives host processes no IPv6 way in. Not run here: the sandbox's default `bridge` has IPv6 off (`docker network inspect bridge`).
- **ASM-38 [NET]**: a root-owned nftables rule on the host's `output` hook keeps host processes of any uid from opening connections to containers on the egress network, while those containers keep their internet access. Not run here.
