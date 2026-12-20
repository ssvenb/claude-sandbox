---
tests: [ASM-37]
verdict: confirmed
---

# 037: with IPv6 on by the daemon's defaults, EnableIPv6=false (or both modes isolated) leaves no way in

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

- Confirmed: as above on Engine 28.0.4 (iptables) and 29.10.2 (iptables, nftables).
- Refuted: uid 4242 reaches a container of `iso4-v6off`, `iso46-v6on` or `iso46-v6inherited` over any address.
- Inconclusive: the stand-ins cannot run with IPv6.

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

## Results

Raw: [results/run.log](results/run.log). Engine 29.10.2, iptables (28.0.4 and 29.10.2/nftables gave the same results):

```text
[iso4-v6inherited] opts: --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated
  host bridge: br-… UP fd0b:d2d6:4404:1::1/64 fe80::685e:48ff:fe7d:2160/64
  host uid 4242 -> v4             : FAILED TimeoutError timed out (uid 4242)
  host uid 4242 -> v6             : CONNECTED listener=::%- local=fd0b:d2d6:4404:1::2 peer=fd0b:d2d6:4404:1::1 (uid 4242)
  host uid 4242 -> link-local     : CONNECTED listener=::%- local=fe80::e4b5:a2ff:fedf:37a peer=fe80::685e:48ff:fe7d:2160 (uid 4242)
[iso4-v6off] opts: --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated --ipv6=false
  recorded: EnableIPv6=false Options=map[com.docker.network.bridge.gateway_mode_ipv4:isolated] …
  host bridge: br-… UP fe80::f0a3:52ff:fe20:9a87/64
  server: v4=10.37.3.1 v6=invalid IP link-local=none
  host uid 4242 -> v4             : FAILED TimeoutError timed out (uid 4242)
[iso46-v6on] opts: --internal -o …gateway_mode_ipv4=isolated -o …gateway_mode_ipv6=isolated --ipv6
  host bridge: br-… UP
  server: v4=10.37.4.1 v6=fd0b:d2d6:4404:2::1 link-local=fe80::70d8:dbff:fe57:e2ff
  host uid 4242 -> v4             : FAILED TimeoutError timed out (uid 4242)
  host uid 4242 -> v6             : FAILED OSError [Errno 101] Network unreachable (uid 4242)
  host uid 4242 -> link-local     : FAILED OSError [Errno 101] Network unreachable (uid 4242)
  container on iso46-v6on -> v6 : CONNECTED …
  -- after a restart of the Docker daemon:
  [iso4-v6off] EnableIPv6=false, host bridge: br-… UP fe80::d04a:d6ff:fea1:bf5c/64
    host uid 4242 -> v4 10.37.3.1: FAILED TimeoutError timed out (uid 4242)
  [iso46-v6inherited] EnableIPv6=true, host bridge: br-… UP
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

**Confirmed** on Engine 28.0.4 (iptables) and 29.10.2 (iptables, nftables), in stand-in host namespaces.

## Limits

- Stand-in host namespaces. The daemon default was set by `default-network-opts`, not by a
  router-advertised IPv6 on a real uplink. No `--ipv6` daemon flag (it only concerns the default bridge).
- A real host with IPv6 routing or `accept_ra` on its bridges was not tried. Inference: with no address
  on the bridge, the host has no on-link route into the subnet, which is what kept it out here.

## Implications

C1 needs **both** settings named in design.md, and the IPv4 mode alone is not enough: the broker's
`network.create` and the compose file must set `EnableIPv6: false` explicitly (or the IPv6 mode
isolated too). The design's sketch already sets both. The broker should check `EnableIPv6` on read-back,
like the gateway (030).
