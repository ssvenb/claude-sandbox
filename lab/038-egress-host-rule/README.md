---
tests: [ASM-38]
verdict: inconclusive
---

# 038: root's nftables output rule keeps host processes off the egress network's containers (stand-ins; a real host is still to run)

## Assumption

> **[NET]** A root-owned nftables table of its own, with a rule on the `output` hook that rejects new connections from the host's processes to a user-defined bridge network's subnet, keeps a process of any uid on the host from opening a TCP connection to a container's port on that network, while the container still opens connections to the internet and gets their answers, and the rule stays in force after the Docker daemon restarts.

Source: [ASM-38](../../research/assumptions.md), page
[research/compose-stack/findings/02-networks.md](../../research/compose-stack/findings/02-networks.md#inter-container-communication-within-one-network)
(condition C6).

## Hypothesis

On a plain bridge network `egress` (10.38.0.0/24), host processes of uid 4242, uid 1000 and root
connect to a container's port without a rule. With root's table [egress-host.nft](egress-host.nft)
(`inet cs_egress_host`, output hook, `ip daddr 10.38.0.0/24 ct state new` → reject), all three are
refused, while the container still reaches an address beyond the host and gets answers. The table is
still there and in force after `dockerd` restarts, on Engine 28.0.4 (iptables) and 29.10.2 (iptables,
nftables), whose own tables Docker rewrites on start. It fails if any host uid connects under the rule,
or the container loses its outbound path, or the table is gone after the restart.

The losing alternative: a TCP-only rule (as the assumption words it). Expected to leave UDP open.

## Criteria

- Confirmed: on a real host (`host-run.sh` with `RESTART_DOCKER=1`) and on all three stand-in daemons,
  every host process's TCP connect is refused under the rule, before and after the Docker restart, and
  the container → internet connection CONNECTED.
- Refuted: any host process connects under the rule, the container's outbound path breaks, or the
  table does not survive the restart, on a real host or any stand-in.
- Inconclusive: no run on a real host (the assumption is about the host's processes and its Docker
  daemon's restart).

## Timebox

30 minutes. Used: about 25.

## Setup and versions

- Stand-in hosts as in [025](../025-isolated-host-out/README.md#setup-and-versions) (privileged dind,
  Engine 28.0.4 / 29.10.2, nftables 1.x from Alpine, kernel 6.8.0-136-generic). Root of the stand-in
  host loads the table with `nft -f`. Docker's restart is `kill` of `dockerd` and a new `dockerd`.
- The container `eg` on `egress` runs [srv.py](srv.py) (TCP 8000) and [udp.py](udp.py) (UDP echo
  7000), and publishes `127.0.0.1:18000→8000` to see what the rule does to published ports. A host
  listener on the gateway address `10.38.0.1:9000` shows that the containers' own connections to the
  host still get answers.
- **"The internet"**: this sandbox's containers have no internet (see [029](../029-icc-off-egress/README.md#setup-and-versions)).
  The stand-in is a server container `st038-inet` outside the stand-in host, reached through its
  forwarding and masquerading.

## How to run

- Here: `./run.sh` (needs Docker that can run `--privileged`; about 3 minutes; writes [results/run.log](results/run.log)).
- **To decide it on a real host** ([host-run.sh](host-run.sh)), in the host's own namespace: as root,
  with Docker Engine ≥ 28, nft, python3 and setpriv:
  ```sh
  cd lab/038-egress-host-rule && sudo RESTART_DOCKER=1 ./host-run.sh
  # RESTART_DOCKER=1 runs `systemctl restart docker` and re-checks: it stops containers that have no
  # restart policy. INET=<ip> INET_PORT=<port> to aim at another internet address than 1.1.1.1:443.
  ```
  It makes network `cs-lab038-egress` (10.238.0.0/24), one container, and table `inet cs_lab038`, and
  removes them. It writes `results/host-run.log` and prints the rule: CONFIRMED if every host line FAILED
  under the rule, before and after the restart, and the internet line CONNECTED. Where the host loads
  its own ruleset (`nftables.service`, firewalld), also reload that (`systemctl reload nftables` /
  `firewall-cmd --reload`) while the table is in place, and see whether `nft list table inet cs_lab038`
  survives. The script was checked inside a stand-in host (Engine 29.10.2, nftables), where the host
  lines were refused under the rule. It has not run on a real host.

## Results

Raw: [results/run.log](results/run.log). Engine 29.10.2, nftables (the other two daemons gave the same lines):

```text
  [no rule] host uid 4242 -> container 10.38.0.2:8000      : CONNECTED listener=0.0.0.0%- local=10.38.0.2 peer=10.38.0.1 (uid 4242)
  [no rule] host uid 4242 -> container UDP 10.38.0.2:7000  : UDP ANSWERED echo:hi (uid 4242)
  [TCP-only rule (losing alternative)] host uid 4242 -> container 10.38.0.2:8000      : FAILED ConnectionRefusedError [Errno 111] Connection refused (uid 4242)
  [TCP-only rule (losing alternative)] host uid 4242 -> container UDP 10.38.0.2:7000  : UDP ANSWERED echo:hi (uid 4242)
  [rule] host uid 4242 -> container 10.38.0.2:8000      : FAILED ConnectionRefusedError [Errno 111] Connection refused (uid 4242)
  [rule] host uid 1000 -> container 10.38.0.2:8000      : FAILED ConnectionRefusedError [Errno 111] Connection refused (uid 1000)
  [rule] host root     -> container 10.38.0.2:8000      : FAILED ConnectionRefusedError [Errno 111] Connection refused (uid 0)
  [rule] host uid 4242 -> published 127.0.0.1:18000: CONNECTED  (uid 4242)
  [rule] host uid 4242 -> container UDP 10.38.0.2:7000  : UDP FAILED PermissionError [Errno 1] Operation not permitted (uid 4242)
  [rule] container -> internet 172.17.0.2:8000   : CONNECTED listener=0.0.0.0%- local=172.17.0.2 peer=172.17.0.3 (uid 0)
  [rule] container -> host listener 10.38.0.1:9000: CONNECTED listener=10.38.0.1%- local=10.38.0.1 peer=10.38.0.2 (uid 0)
  [rule] other container on egress -> container: CONNECTED listener=0.0.0.0%- local=10.38.0.2 peer=10.38.0.3 (uid 0)
  -- restart of the Docker daemon
  table after restart: table inet cs_egress_host { chain output { … ct state new counter packets 4 bytes 240 reject with tcp reset ip daddr 10.38.0.0/24 ct state new counter packets 1 bytes 30 reject with icmp port-unreachable } }
  docker's tables after restart: table ip docker-bridges;table ip6 docker-bridges;table inet cs_egress_host;
  [rule, after dockerd restart] host uid 4242 -> container 10.38.0.2:8000      : FAILED ConnectionRefusedError [Errno 111] Connection refused (uid 4242)
  [rule, after dockerd restart] host uid 4242 -> container UDP 10.38.0.2:7000  : UDP FAILED PermissionError [Errno 1] Operation not permitted (uid 4242)
  [rule, after dockerd restart] container -> internet 172.17.0.2:8000   : CONNECTED listener=0.0.0.0%- local=172.17.0.2 peer=172.17.0.3 (uid 0)
```

Observed, on all three daemons:

- Without the rule, every host uid reaches the container over TCP and UDP (C6's exposure).
- Under the rule, TCP from uid 4242, uid 1000 and root is refused at once (reset), and UDP is refused.
  The container still reaches the outside stand-in and gets answers. Its connections to a host listener
  still get answers too (they are not `new` in the output hook).
- **A TCP-only rule leaves UDP open** (the losing alternative). The rule needs the second, catch-all line.
- **The published port stops working**: `127.0.0.1:18000` accepts (docker-proxy, a host process,
  answers), but no data comes back. docker-proxy's own connection to the container is refused by the rule.
- After `dockerd` restarts, root's table is unchanged (with its counters), beside Docker's rebuilt
  tables (`ip nat`/`ip filter` on iptables, `ip docker-bridges` on nftables), and still in force.
- Another container on the same network still reaches it. That is ICC, [029](../029-icc-off-egress/README.md).

## Verdict

**Inconclusive.** In stand-in host namespaces, on Engine 28.0.4 (iptables) and 29.10.2 (iptables and
nftables), every observation matched the hypothesis for TCP, including after a restart of `dockerd`.
The assumption is about a real host's processes and its Docker daemon's restart (`systemctl restart
docker` there, a `kill` and a new `dockerd` here), and no real host was available. `host-run.sh`
decides it. Either way, the rule needs a catch-all line for other protocols (UDP).

## Limits

- What is missing: a real host. These are stand-in host namespaces. Docker's restart was a `kill` and
  a new `dockerd`, not `systemctl restart docker`. Nothing else here manages the ruleset, whereas a real
  host may run a firewall manager that flushes it on reload (`nftables.service` with `flush ruleset`,
  firewalld). The table must then be installed by a unit ordered after it, and checked by
  install-host.sh.
- IPv4 only: the egress network had IPv6 off. If it had IPv6, the table needs an `ip6 daddr` rule too.
- The rule is by subnet. A rule by bridge name (`oifname "br-egress"`) would not depend on the subnet. Not tried.

## Implications

- If `host-run.sh` confirms it, C6's second half holds: with root's table, no local user reaches an
  agent's or demo's listener on the egress network, and those containers keep their outbound traffic.
  Write the table with a TCP reset line **and** a catch-all reject, as [egress-host.nft](egress-host.nft) does.
- Ports must not be published from egress containers. They would break (docker-proxy is a host process).
  The design already relays over `box-<R>`/`sib-<R>` instead ([036](../036-web-relay-run-network/README.md)).
- Observed beside the assumption: egress containers reach host services on the gateway address
  (`10.38.0.1:9000` connected). Host services that listen on `0.0.0.0` are open to agent containers,
  as on today's default bridge. That direction is not part of C6.
