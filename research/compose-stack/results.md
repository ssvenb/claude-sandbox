**Feasibility:** no assumptions

# The PoC engineer's verdicts on ASM-25..ASM-38, and what they change

Source: the experiments [lab/025..038](../../lab/README.md) (pull request #501), run on 2026-12-20,
read on 2026-12-20. They ran in a nested sandbox (kernel 6.8.0), mostly inside privileged "stand-in
host" containers running their own Docker Engine 28.0.4 or 29.10.2, on the iptables and the nftables
backends ([lab/README.md](../../lab/README.md)). Not one ran on a real host. Each row below is
**Fact** from the experiment's README (Verdict, Results, Limits) unless it says **Inference**. The
rows of [../assumptions.md](../assumptions.md) carry the statuses. The rows stay on the finding pages
that state them, so this page has none of its own.

## Verdicts

| ID | Experiment | Status | What it showed | What it changes |
|---|---|---|---|---|
| ASM-25 [NET] | [lab/025-isolated-host-out](../../lab/025-isolated-host-out/README.md) | inconclusive | In stand-ins on all three daemons, uid 4242 in the "host" namespace connected to a container on a plain and on a plain `--internal` network, and timed out on an isolated internal one; a member of the isolated network connected. No real host | C1 is needed in any case: a plain `--internal` network lets every local user in. Whether the isolated mode keeps a **real** host's users out is still to run ([below](#the-real-host-runs-an-open-step-for-the-user)) |
| ASM-26 [NET] | [lab/026-cross-network-netadmin](../../lab/026-cross-network-netadmin/README.md) | doable | A container only on X, also with `NET_ADMIN`, a route to Y or a claimed address, reaches no container only on Y: plain, internal, isolated and mixed pairs, both backends, Engines 28.0.4 and 29.10.2 | C3's basis holds. The weak point is never a lone client, but a service on several networks (C4) |
| ASM-27 [NET] | [lab/027-ingress-names-network](../../lab/027-ingress-names-network/README.md) | doable | Unprivileged `SO_BINDTODEVICE` listeners (one per interface, `--cap-drop ALL`) receive a client on X on X's listener, also when it aims at the service's Y address; the local address then names Y | C4: tell the caller by the **ingress device**, never by the local address. Interface names follow connection order, so map device → network by address or MAC at start and for each network joined later |
| ASM-28 [NET] | [lab/028-spoofed-source](../../lab/028-spoofed-source/README.md) | **not doable** | On **isolated** networks, a `NET_ADMIN` client on X that claims an address in Y's subnet **completes** a connection to a service with per-device listeners (12 of 12 over three daemons). The connection still arrives on **X's** listener. On plain networks every attempt failed. With `net.ipv4.conf.all.rp_filter=1` in the service all 30 spoofed attempts failed, and honest clients still connected | C4 drops "or the peer address's subnet": the peer address is whatever such a client claims. **No network identity is lost** if the service decides by the ingress device alone. Defence in depth: `rp_filter=1` per service, and refuse and log a peer outside the listener's subnet |
| ASM-29 [NET] | [lab/029-icc-off-egress](../../lab/029-icc-off-egress/README.md) | inconclusive | No `br_netfilter` here. Without it every daemon **refuses** `enable_icc=false` (fails closed). With `DOCKER_IGNORE_BR_NETFILTER_ERROR=1` Docker records the option but members **still connect**. A root nftables **bridge** table plus an inet `forward` rule kept members apart (the `NET_ADMIN` hairpin too) with outbound traffic kept | install-host.sh must check `br_netfilter`; the broker and the unit must **never** set `DOCKER_IGNORE_BR_NETFILTER_ERROR`. Root's nftables bridge + forward tables are the alternative where the module is unwanted (shown in stand-ins only) |
| ASM-30 [NET] | [lab/030-api-version-isolated](../../lab/030-api-version-isolated/README.md) | doable | `/v1.41` makes the isolated network exactly as `/v1.48` on 28.0.4 and 29.10.2 (bridge without IPv4 address). **Engine 27.5.1 refuses** the option with 400 "unknown gateway mode isolated", at every path. The recorded `IPAM.Gateway` does **not** tell isolated from open (28.0.4 records none for an open network either) | The broker can stay at `/v1.41`. Older engines **fail closed**. The broker reads back what it made: `Internal`, `EnableIPv6: false`, both gateway modes `isolated`, and (it is root) **no IPv4 address on `br-<id[:12]>`**, never the recorded gateway |
| ASM-31 | [lab/031-network-scale](../../lab/031-network-scale/README.md) | doable | 300 isolated `/28`s with the default pools untouched; one container on 150 of them answered on each; the slowest single op 0.342 s (a connect, 28.0.4) | Figures [below](#scale-and-timing-031). The broker's own `/28` range works (D4) |
| ASM-32 | [lab/032-run-outlives-recreate](../../lab/032-run-outlives-recreate/README.md) | doable | A run container made outside the compose file outlives `up -d --force-recreate` of the sandbox service; the network survives; the new service reconnects and takes the run back. The run could not reach its service for **about 3.5 s**, mostly the holder's DNS wait. The alias moves with the reconnection | The re-created service must reconnect itself (Docker does not carry memberships over). Run-side clients retry |
| ASM-33 | [lab/033-liveness-by-container-id](../../lab/033-liveness-by-container-id/README.md) | doable | A held connection sees a run container's end within **0.03 s** of a kill or removal; a poll within one interval plus about 0.1 s; after re-creation exactly the live runs are taken back | `open_run` takes the container id. Held connection as the main signal, a **5 s poll** through `sandbox.inspect` at start and for a hung (paused) container |
| ASM-34 | [lab/034-job-executor-container](../../lab/034-job-executor-container/README.md) | **not doable** | With today's `jobs.run` unchanged, a **double-forked `setsid` escapee survives** a job's timeout kill in the job container (today the systemd user scope catches it; a container has none). Everything else held: 64 MiB limits on answer and stderr, the group, session and descendant kill, latency **+1 ms** median (+1.4 ms p95) against the 0.3 s bound. **Variant b**, an executor that sweeps its container whenever no job runs, killed the escapee | The executor (J3) stands, but needs the **sweep** (variant b) or **one container per long job** to keep SVC-42. `job-<R>` has the run's end as a backstop; the static `jobs` executor has none, so it needs the sweep |
| ASM-35 | [lab/035-root-unit-compose](../../lab/035-root-unit-compose/README.md) | doable | Root's `Type=oneshot` + `RemainAfterExit` unit with `docker compose … up -d` started the stack after a (container) reboot without a login; `--force-recreate <service>` left other services, run containers and networks alone (Compose v5.8.1) | R1 + `stack.restart` (D3) holds. Run containers are not restarted after a reboot (no restart policy), by intent |
| ASM-36 | [lab/036-web-relay-run-network](../../lab/036-web-relay-run-network/README.md) | doable, **with a condition** | The web server relays HTTP and a WebSocket over `sib-<R>` with no port published. With its listener on `0.0.0.0` the agent on the same run network **reaches** it; bound to the front interface, it does not | The web server's listener is bound to the `front` interface (`SO_BINDTODEVICE`, found by its address at start), never `0.0.0.0`: C4 applies to the web server too |
| ASM-37 [NET] | [lab/037-ipv6-default-on](../../lab/037-ipv6-default-on/README.md) | inconclusive | In stand-ins: with IPv6 on by `default-network-opts`, an isolated-IPv4 network that inherits IPv6 is **open over IPv6** (the losing case); with `EnableIPv6: false`, or both modes isolated, no way in | Whatever a real host shows, C1 needs **both**: `EnableIPv6: false` explicit (or the IPv6 mode isolated too), and the broker checks `EnableIPv6` on read-back |
| ASM-38 [NET] | [lab/038-egress-host-rule](../../lab/038-egress-host-rule/README.md) | inconclusive | In stand-ins, root's table (`output` hook, reject new connections to the egress subnet) kept every host uid off a container's TCP port, the container kept its outbound traffic, and the rule survived a `dockerd` restart. With a TCP-only rule, **UDP** still got through | The table needs a TCP reset line **and** a catch-all reject ([lab/038's egress-host.nft](../../lab/038-egress-host-rule/egress-host.nft)), an `ip6` rule if egress ever has IPv6, and, where `nftables.service` or firewalld reload the ruleset, a unit ordered after them and a check in install-host.sh. Egress containers still reach host services on the gateway address (outside C6) |

## Scale and timing (031)

Seconds per operation, median / p95 / max, at 300 networks and one container on 150 of them
([lab/031](../../lab/031-network-scale/README.md)); in parentheses the median of the first and the
last tenth:

| Daemon | create (300) | connect (149) | disconnect (149) | remove (300) |
|---|---|---|---|---|
| 29.10.2 iptables | 0.063 / 0.078 / 0.115 (0.054 → 0.075) | 0.144 / 0.168 / 0.196 (0.143 → 0.144) | 0.049 / 0.065 / 0.106 | 0.081 / 0.099 / 0.118 |
| 29.10.2 nftables | 0.057 / 0.065 / 0.078 (0.055 → 0.060) | 0.141 / 0.166 / 0.179 (0.126 → 0.159) | 0.057 / 0.068 / 0.101 | 0.048 / 0.060 / 0.071 |
| 28.0.4 iptables | 0.056 / 0.071 / 0.092 (0.056 → 0.060) | 0.156 / 0.237 / **0.342** (0.125 → 0.181) | 0.063 / 0.085 / 0.095 | 0.080 / 0.095 / 0.114 |

- **Fact**: connect time grows with the number of networks the container is already on (28.0.4
  and 29.10.2 nftables), and is flat on 29.10.2 iptables. Several hundred per container was not tried,
  nor concurrent operations.
- **Inference** (medium-high): 300 networks are about 100 runs at 3 each. A run start costs 3 creates
  and 6–8 connects, roughly **1–1.5 s** in sequence, which matches the design's estimate. Beyond 150
  networks on one service container, connect times on Engine 28 should be measured again.

## The verdict on "networks only", restated

- **Shown** (stand-ins, `doable`): membership grants reach, and nothing else does, between
  containers, on both backends, even with `NET_ADMIN` (ASM-26); a multi-homed service tells the
  caller's network by the ingress device (ASM-27), and a spoofed peer address changes nothing about
  that device (lab/028); the broker's API version makes isolated networks and older engines fail
  closed (ASM-30); scale (ASM-31); the run containers, liveness, root's unit and the web relay
  (ASM-32, -33, -35, -36).
- **Refuted, and what that means**: ASM-28 says a spoofed connection does not complete. It does, on
  isolated networks. It refutes **the peer address as a name of the network**, not the ingress
  device. With C4 restated as "by ingress device only", it costs no identity: the spoofer is X's
  principal acting as X's principal with a lying peer address. ASM-34 refutes today's `jobs.run`
  unchanged as the executor; the sweep (variant b) restores SVC-42 and does not touch C5.
- **Still resting on a real host** (`inconclusive`): ASM-25 (other local users kept off isolated
  networks), ASM-29 (egress members kept apart, with `br_netfilter`), ASM-37 (no IPv6 way in) and
  ASM-38 (root's egress rule on a real host and across `systemctl restart docker`). ASM-25, ASM-37
  and ASM-38 matched their hypotheses in the stand-ins. **ASM-29's hypothesis (ICC off with
  `br_netfilter` loaded) has not run anywhere**: the sandbox has no `br_netfilter`, Docker refused the
  option without it, and under `DOCKER_IGNORE_BR_NETFILTER_ERROR` the members still connected. Only
  root's nftables alternative ran, and only in stand-ins. Until all four are `doable`, **variant T
  (tokens kept) is the safe start**: under T the tokens still name the caller if any of them fails
  on a real host.

**Inference** (medium-high): no result so far refutes the user's condition at container granularity.
The two refutations change how it is met (C4's wording, the executor's sweep), not whether.

## The real-host runs: an open step for the user

Each needs root on a real host with Docker Engine ≥ 28, python3 and setpriv (util-linux), and network
access to pull `python:3.12-alpine`. Each removes what it makes and writes
`results/host-run.log` in its experiment's directory. Run 025, 037 and 038 on each firewall backend
in use (`"firewall-backend": "nftables"` in `daemon.json` for the second). Commands from each
experiment's `host-run.sh` and README:

```sh
# ASM-25: isolated internal network vs host processes of another uid
cd lab/025-isolated-host-out && sudo ./host-run.sh        # PROBE_UID=<uid>, default 65534
#   CONFIRMED if the probe uid CONNECTED on plain and internal, FAILED on isolated,
#   and the container on isolated CONNECTED.

# ASM-29: ICC off on an egress network, with br_netfilter
sudo modprobe br_netfilter
cd lab/029-icc-off-egress && sudo ./host-run.sh           # INET=<ip> INET_PORT=<port>, default 1.1.1.1:443
#   CONFIRMED if b -> a, a -> b and the NET_ADMIN hairpin FAILED and both internet lines CONNECTED.

# ASM-37: IPv6 on by the daemon's default (restarts Docker twice; stops containers without a restart policy)
cd lab/037-ipv6-default-on && sudo I_MAY_RESTART_DOCKER=1 ./host-run.sh
#   RESTART_CMD=... if Docker is not a systemd unit; on the nftables backend set
#   net.ipv6.conf.all.forwarding=1 first.
#   CONFIRMED if every host line of iso4-v6off and iso46-v6inherited FAILED
#   (iso4-v6inherited is the losing case, open over IPv6).

# ASM-38: root's nftables rule on the egress network (RESTART_DOCKER=1 runs systemctl restart docker)
cd lab/038-egress-host-rule && sudo RESTART_DOCKER=1 ./host-run.sh
#   CONFIRMED if every host line FAILED under the rule, before and after the restart,
#   and the internet line CONNECTED. Where nftables.service or firewalld manage the ruleset, also
#   reload them (systemctl reload nftables / firewall-cmd --reload) with the table in place and
#   check that `nft list table inet cs_lab038` survives.
```

The logs go back to a PoC engineer, whose verdict sets the four rows. When all four are `doable`,
D2 can switch T to N. If ASM-25 or ASM-37 fails, N is out and T stays (the services' listeners would
be open to other local users, and only the tokens would stop them). If ASM-29 fails, egress uses
root's bridge and forward tables or one egress network per run (D10). If ASM-38 fails, C6 is not met
for agent and demo ports, which is no worse than today (D12).
