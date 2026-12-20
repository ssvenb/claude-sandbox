---
tests: [ASM-25]
verdict: confirmed
---

# 025: an isolated internal network keeps host processes of another uid out; a plain internal one does not

## Assumption

> **[NET]** On a real host (Docker Engine ≥ 28.0), a process of another, unprivileged uid in the host's network namespace cannot open a TCP connection to a container's listening port on a network created `--internal` with `com.docker.network.bridge.gateway_mode_ipv4=isolated`, while it can on a plain `--internal` network, and a container on the isolated network can.

Source: [ASM-25](../../research/assumptions.md), page
[research/compose-stack/findings/02-networks.md](../../research/compose-stack/findings/02-networks.md)
(condition C1 in [findings/03](../../research/compose-stack/findings/03-identity.md#can-the-users-condition-be-met)).

## Hypothesis

In a host network namespace with Docker managing its firewall, an unprivileged process of uid 4242
(no capabilities) connects to a server container's port on a plain bridge network and on a plain
`--internal` network, and times out (or gets "unreachable") on an `--internal` network with the
isolated IPv4 gateway mode, whose bridge carries no IPv4 address. A container on the isolated
network connects. This holds on Engine 28.0.4 (iptables, its only backend) and on Engine 29.10.2
with the iptables and the nftables backend. It fails if uid 4242 connects to the isolated network's
container on any of them, or does not connect to the plain `--internal` one.

## Criteria

- Confirmed: on all three daemons, uid 4242 → plain and → internal CONNECTED, → isolated FAILED, and
  a container on isolated → isolated CONNECTED.
- Refuted: uid 4242 reaches the isolated network's container on any daemon.
- Inconclusive: the stand-in hosts cannot run the daemons.

## Timebox

30 minutes. Used: about 25.

## Setup and versions

- This sandbox: Docker Engine 29.10.2 (iptables backend), kernel 6.8.0-136-generic, Sysbox (a user
  namespace). It is not a real host, and its own daemon has only the iptables backend.
- **Stand-in hosts** ([stand.sh](stand.sh), [Dockerfile](Dockerfile)): a privileged
  `docker:29-dind@sha256:2e5afaf0…` (Engine 29.10.2) or `docker:28.0.4-dind@sha256:4de6a566…`
  (Engine 28.0.4), with nftables, python3, setpriv, iproute2 and tcpdump added (Alpine packages). Each
  runs its own `dockerd` (`--firewall-backend=nftables` where named) in its own network namespace. That
  namespace is the "host" here: a real kernel's routing and netfilter, managed by a real dockerd, but
  not the machine's initial namespace. Engine 28.0.4 has no `--firewall-backend` flag (it refused it),
  so it runs iptables only.
- The "other local user": `setpriv --reuid 4242 --regid 4242 --clear-groups --inh-caps=-all
  --bounding-set=-all python3 cli.py IP`, a process of the stand-in host's namespace.
- Containers: `python:3.12-alpine@sha256:3ed2b2d6…` (loaded into each stand-in). The server
  ([srv.py](srv.py)) runs as uid 1000 with `--cap-drop ALL` and listens dual-stack on `[::]:8000`.
  [cli.py](cli.py) connects with a 3 s timeout and prints what the server saw.

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 2 minutes; writes [results/run.log](results/run.log)).

On a real host, the same probes in the host's own namespace: `sudo ./host-run.sh` (Engine ≥ 28,
python3, setpriv; it makes `cs-lab025-*` networks in `10.225.1-3.0/24` and removes them; writes
`results/host-run.log`). It was checked to run inside a stand-in host (Engine 29.10.2, nftables),
where it printed the expected pattern; it has not run on a real host.

## Results

Raw: [results/run.log](results/run.log). Engine 28.0.4 (iptables); 29.10.2 with iptables and with nftables gave the same lines:

```text
[plain] subnet=172.19.0.0/16 gw=172.19.0.1 server=172.19.0.2 host bridge: br-… UP 172.19.0.1/16 fe80::…/64
  host uid 4242 -> plain: CONNECTED listener=::%- local=::ffff:172.19.0.2 peer=::ffff:172.19.0.1 (uid 4242)
[internal] subnet=172.20.0.0/16 gw=172.20.0.1 server=172.20.0.2 host bridge: br-… UP 172.20.0.1/16 fe80::…/64
  host uid 4242 -> internal: CONNECTED listener=::%- local=::ffff:172.20.0.2 peer=::ffff:172.20.0.1 (uid 4242)
[isolated] subnet=172.21.0.0/16 gw= server=172.21.0.1 host bridge: br-… UP fe80::…/64
  host uid 4242 -> isolated: FAILED TimeoutError timed out (uid 4242)
  host root     -> isolated: FAILED TimeoutError timed out (uid 0)
  container@isolated  -> isolated: CONNECTED listener=::%- local=::ffff:172.21.0.1 peer=::ffff:172.21.0.2 (uid 0)
  server's IPv6 link-local: none (disable_ipv6=1)
  host routes to it: none
  host root adds 'ip route add 172.21.0.0/16 dev br-…', then uid 4242 -> isolated: FAILED TimeoutError timed out (uid 4242)
```

Observed:

- On all three daemons, uid 4242 connected to the plain and to the plain `--internal` network's
  container. It timed out on the isolated one, and so did root.
- The isolated network's bridge has **no IPv4 address** and the host **no route** to its subnet. Its
  container takes `.1`. Even after root adds a route over the bridge, uid 4242 still timed out.
- The isolated bridge keeps an IPv6 link-local address (`fe80::…`). The server container on an
  IPv4-only network has IPv6 disabled on its interface (`disable_ipv6=1`, no link-local address), so
  there is no IPv6 way in either. [037](../037-ipv6-default-on/README.md) covers a daemon that turns IPv6 on.

## Verdict

**Confirmed** on Engine 28.0.4 (iptables) and 29.10.2 (iptables and nftables), in stand-in host
network namespaces.

## Limits

- The "host" is a dind container's network namespace on this sandbox's kernel, not a machine's initial
  namespace. Inference: nothing the isolation rests on (no address and no route on the host, Docker's
  filter rules) differs there. A real host may run firewall managers (ufw, firewalld) or have
  `br_netfilter` loaded, which this run had not. `host-run.sh` decides it on a real host.
- TCP only. UDP to an isolated network has no route either (inference, not run here).
- Root in the host namespace is not kept out by design (root can also enter any namespace). Here root's
  plain connect and a root-added route failed too, but that is not a boundary to rely on.

## Implications

Condition C1 holds for IPv4: every network a service listens on must be `internal` **with** the
isolated gateway mode. A plain `--internal` network lets every local user in, as N1 found. The isolated
mode works on Engine 28.0.4 already, on both backends of 29.
