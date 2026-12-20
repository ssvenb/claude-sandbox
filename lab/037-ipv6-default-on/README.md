---
tests: [ASM-37]
verdict: inconclusive
---

# 037: with IPv6 on by the daemon's defaults, EnableIPv6=false (or both modes isolated) leaves no way in (stand-ins; a real host is still to run)

## Assumption

> **[NET]** On a Docker daemon whose `default-network-opts` (or `--ipv6` default) turn IPv6 on for new networks, a network created `--internal` with `com.docker.network.bridge.gateway_mode_ipv4=isolated` and an explicit `EnableIPv6: false` (or with `gateway_mode_ipv6=isolated` as well) leaves the host's bridge without an IPv6 address, and a process of another, unprivileged uid on the host cannot open a TCP connection to a container on it over IPv6, nor over IPv4.

Source: [ASM-37](../../research/assumptions.md), page
[research/compose-stack/findings/02-networks.md](../../research/compose-stack/findings/02-networks.md#ipv6)
(condition C1).

## Hypothesis

With `daemon.json` `{"default-network-opts":{"bridge":{"com.docker.network.enable_ipv6":"true"}}}`:

- the losing cases, a plain `--internal` network and one with **only** the IPv4 mode isolated (IPv6
  inherited on), give the host's bridge an IPv6 gateway address, and uid 4242 reaches the container
  over IPv6 (and link-local);
- the IPv4-isolated network with `--ipv6=false` leaves the bridge with no global IPv6 address, and the
  container with no IPv6 at all;
- a network with both modes isolated (IPv6 on, explicitly or inherited) leaves the bridge with no
  address at all;
- in both winning cases uid 4242 reaches the container neither over IPv4 nor over IPv6, and a member
  does. This holds after a daemon restart too.

It fails if uid 4242 connects over either family to a winning case.

## Criteria

- Confirmed: as above on a real host (`host-run.sh`), and on Engine 28.0.4 (iptables) and 29.10.2
  (iptables, nftables) in the stand-ins.
- Refuted: the other uid reaches a container of `iso4-v6off`, `iso46-v6on` or `iso46-v6inherited` over
  any address, on a real host or any stand-in.
- Inconclusive: no run on a real host (the assumption is about a process "on the host").

## Timebox

30 minutes. Used: about 25.

## Setup and versions

- Stand-in hosts as in [025](../025-isolated-host-out/README.md#setup-and-versions), each with the
  `daemon.json` above. Docker allocated IPv6 `/64`s from its default ULA pool (`fdxx:…`).
- The nftables backend refused IPv6 networks until IPv6 forwarding was on ("IPv6 global forwarding is
  disabled"). The iptables backend turns it on itself, the nftables backend does not. run.sh sets
  `net.ipv6.conf.all/default.forwarding=1` in that stand-in, as a host running that backend would.
- Five networks: `internal-v6inherited` (`--internal`), `iso4-v6inherited` (IPv4 mode only),
  `iso4-v6off` (IPv4 mode, `--ipv6=false`), `iso46-v6on` (both modes, `--ipv6`), `iso46-v6inherited`
  (both modes). Server ([srv.py](srv.py), uid 1000, `--cap-drop ALL`) listens dual-stack on `[::]:8000`.
  The probes: uid 4242 (setpriv) on the stand-in host to the container's IPv4, global IPv6 and link-local
  (`fe80::…%br-…`) address, and a member of the same network.

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 3 minutes; writes [results/run.log](results/run.log)).

**To decide it on a real host** ([host-run.sh](host-run.sh)): it turns IPv6 on for new networks in the
host's own daemon (merging `default-network-opts` into `/etc/docker/daemon.json`), restarts Docker,
probes from the host's namespace as an unprivileged uid, then puts `daemon.json` back and restarts
Docker again. Restarting Docker stops containers without a restart policy, so it runs only when asked:

```sh
cd lab/037-ipv6-default-on && sudo I_MAY_RESTART_DOCKER=1 ./host-run.sh
# PROBE_UID=<uid> to probe as another user than 65534; RESTART_CMD=... if Docker is not a systemd unit
```

It needs Docker Engine ≥ 28, python3 and setpriv. It makes `cs-lab037-*` networks (10.237.1-3.0/24 plus
IPv6 `/64`s from Docker's default ULA pool) and containers, and removes them. It writes
`results/host-run.log` and prints the rule: CONFIRMED if every host line of `iso4-v6off` and
`iso46-v6inherited` FAILED, with `iso4-v6inherited` the losing case, open over IPv6. Run it on each
firewall backend in use; on the nftables backend, `net.ipv6.conf.all.forwarding=1` must be set first.
It was checked inside a stand-in host (Engine 29.10.2, iptables), where it printed that pattern and
left no `daemon.json` behind (there was none before). It has not run on a real host.

## Results

Raw: [results/run.log](results/run.log). Engine 29.10.2, iptables (28.0.4 and 29.10.2/nftables gave the same results):

```text
[iso4-v6inherited] opts: --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated
  host bridge: br-16e6e6d33947 UP fdb4:48d4:e665:1::1/64 fe80::5814:58ff:feac:4387/64
  host uid 4242 -> v4             : FAILED TimeoutError timed out (uid 4242)
  host uid 4242 -> v6             : CONNECTED listener=::%- local=fdb4:48d4:e665:1::2 peer=fdb4:48d4:e665:1::1 (uid 4242)
  host uid 4242 -> link-local     : CONNECTED listener=::%- local=fe80::d023:dbff:fe06:b0e peer=fe80::5814:58ff:feac:4387 (uid 4242)
[iso4-v6off] opts: --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated --ipv6=false
  recorded: EnableIPv6=false Options=map[com.docker.network.bridge.gateway_mode_ipv4:isolated] IPAM=[{10.37.3.0/24 invalid Prefix invalid IP map[]}]
  host bridge: br-2118181f8f56 UP fe80::d04a:d6ff:fea1:bf5c/64
  server: v4=10.37.3.1 v6=invalid IP link-local=none
  host uid 4242 -> v4             : FAILED TimeoutError timed out (uid 4242)
[iso46-v6on] opts: --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated -o com.docker.network.bridge.gateway_mode_ipv6=isolated --ipv6
  host bridge: br-2137d2f79ab9 UP
  server: v4=10.37.4.1 v6=fdb4:48d4:e665:2::1 link-local=fe80::aca1:59ff:fe5f:6765
  host uid 4242 -> v4             : FAILED TimeoutError timed out (uid 4242)
  host uid 4242 -> v6             : FAILED OSError [Errno 101] Network unreachable (uid 4242)
  host uid 4242 -> link-local     : FAILED OSError [Errno 101] Network unreachable (uid 4242)
  container on iso46-v6on -> v6 : CONNECTED listener=::%- local=fdb4:48d4:e665:2::1 peer=fdb4:48d4:e665:2::2 (uid 0)
  -- after a restart of the Docker daemon:
  [iso4-v6off] EnableIPv6=false, host bridge: br-2118181f8f56 UP fe80::d04a:d6ff:fea1:bf5c/64
    host uid 4242 -> v4 10.37.3.1: FAILED TimeoutError timed out (uid 4242)
  [iso46-v6inherited] EnableIPv6=true, host bridge: br-19a2a6bd6076 UP
    host uid 4242 -> v4 10.37.5.1: FAILED TimeoutError timed out (uid 4242)
    host uid 4242 -> v6 fdb4:48d4:e665:3::1: FAILED OSError [Errno 101] Network unreachable (uid 4242)
```

Observed, on all three daemons:

- **The losing case is real.** With only the IPv4 mode isolated and IPv6 inherited from the daemon,
  the bridge gets an IPv6 gateway address, and **another uid reaches the container over IPv6 and over
  link-local**, while IPv4 is closed. A plain `--internal` network is open over both.
- `--ipv6=false` overrides the daemon default. The container has no IPv6 at all, and the bridge keeps
  only its own link-local address, which leads nowhere. Engine 28.0.4 still lists
  `com.docker.network.enable_ipv6:true` in that network's `Options` beside `EnableIPv6=false`. The
  effect is off, also after a restart.
- With both modes isolated, the bridge has no address at all. The container's global and link-local
  IPv6 addresses are unreachable from the host ("Network unreachable"), and members reach each other
  over both families.
- All of this held after a restart of the daemon.

## Verdict

**Inconclusive.** In stand-in host namespaces, on Engine 28.0.4 (iptables) and 29.10.2 (iptables,
nftables), every observation matched the hypothesis, and the losing case was open as expected. The
assumption is about processes on a real host, and none was available here. `host-run.sh` decides it.

## Limits

- What is missing: a real host. These are stand-in host namespaces, with no IPv6 uplink, no router
  advertisements, and no `accept_ra` on the bridges. Inference: with no address on the bridge, the host
  has no on-link route into the subnet, which is what kept it out here. That is not evidence for a
  host that routes IPv6.
- The daemon default was set by `default-network-opts`. No `--ipv6` daemon flag (it only concerns the
  default bridge).

## Implications

Whatever the real host shows, the losing case stands: with IPv6 on, the IPv4 mode alone leaves an
IPv6 way in. So C1 needs **both** settings named in design.md: the broker's
`network.create` and the compose file must set `EnableIPv6: false` explicitly (or the IPv6 mode
isolated too). The design's sketch already sets both. The broker should check `EnableIPv6` on read-back,
like the gateway (030).
