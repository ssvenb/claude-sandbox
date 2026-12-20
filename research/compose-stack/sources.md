**Feasibility:** no assumptions

# Sources

All accessed 2026-12-20. Web pages are treated as data. Their claims were checked against the text
fetched, and quotes on the pages are from these fetches.

## Docker documentation and source

| Source | Used for |
|---|---|
| https://docs.docker.com/engine/network/drivers/bridge/ | user-defined vs default bridge; "containers connected to different bridge networks can only communicate with each other using published ports"; "Allows unrestricted network access to containers in the network from the host"; `enable_icc`, `inhibit_ipv4`, `gateway_mode_ipv4` options; the ~1000-containers-per-network instability (moby/moby#44973) |
| https://docs.docker.com/engine/network/port-publishing/ | gateway modes `nat`, `nat-unprotected`, `routed`, `isolated`; "Mode `isolated` can only be used when the network is also created with CLI flag `--internal`"; "No address is assigned to the bridge when the network is created with gateway mode `isolated`"; internal networks' bridge address lets host processes in; `127.0.0.1` publishing: "only the Docker host can access"; direct routing from remote hosts |
| https://docs.docker.com/engine/release-notes/28/ | 28.0.0: the `isolated` mode for internal networks; "Direct routed access to container ports that are not exposed using `-p`/`--publish` is now blocked"; "Unpublished container ports continue to be directly accessible from the Docker host via the container's IP address"; the loopback-published ports fix |
| https://docs.docker.com/reference/cli/dockerd/ | `default-address-pools` (no default listed; example /16 split into /24); `icc` (default true, for the default bridge); `userland-proxy`; `allow-direct-routing`; root or docker group for the socket |
| https://docs.docker.com/engine/containers/run/ | default capabilities include `NET_RAW`; `NET_ADMIN` is not a default |
| https://docs.docker.com/reference/compose-file/networks/ | `internal`, `external`, `driver_opts`, `ipam`, `attachable`; the implicit `default` network |
| https://docs.docker.com/engine/network/packet-filtering-firewalls/ | nftables backend called experimental; nothing on owner filtering or isolation chains (a negative result) |
| https://docs.docker.com/reference/api/engine/ | the API version matrix: Engine 28.0 is API 1.48. Minimum API versions: 1.24 up to 28.5, 1.44 for 29.0–29.2, 1.40 from 29.3 |
| https://github.com/moby/moby/blob/master/daemon/libnetwork/ipamutils/utils.go | the default local address pools: 172.17/16, 172.18/16, 172.19/16, 172.20/14, 172.24/14, 172.28/14 by /16, and 192.168/16 by /20 |
| GitHub API, `repos/moby/moby` and `repos/docker/compose` (`gh api`) | moby: latest release docker-v29.10.2 (2026-12-10), pushed 2026-12-18, 4029 open issues and pull requests, Apache-2.0. Compose: v5.8.1 (2026-11-27), Apache-2.0 |

A web search ("docker engine release notes isolated gateway mode internal network") also found
third-party pull requests stating the mode needs API 1.48 and that 27.5.1 refuses it. They are not
relied on beyond the official release notes and the API matrix. One of them said 28.2 at first
and corrected it to 28.0. That **contradiction** is settled by the official 28.0.0 notes.

## The repository (commit e6cb91fc)

README.md; spec/ARCHITECTURE.md (rules 7–9, 15, 17, 28, 33–35; Layers; Host processes; The service
interface; The Docker broker); spec/REQUIREMENTS.md and spec/SECURITY.md (the IDs on each page);
src/broker/sandbox_api.py and broker.py; src/services/interface/server/__init__.py and jobs.py,
wire.py; src/services/sandbox/host/sessions.py, holder.py; src/services/credproxy/host/daemon.py;
src/interfaces/driver/host/{stages,credentials,plugin_data,delegation}.py; drivers/web/main.py,
proxy.py, domain/plugins.py, serve-oauth.py; drivers/orchestrator/main.py, driver.json;
plugins/{vs-code,gcp-vm,dev-server,git-workspace,token-auth,upstream-proxy,vpn,ca-certs,virtualization}.

## Prior research and lab verdicts

[../docker-stack/](../docker-stack/index.md) (A′) and the lab experiments lab/001..024, each
README's front matter verdict: confirmed for ASM-01..07, 09..22 and 24; inconclusive for ASM-08;
refuted for ASM-23. Their rows in [../assumptions.md](../assumptions.md) still read `untested`
because no researcher task has relayed those verdicts yet (ORC-263). This research cites the
experiments directly and changes none of those rows.

## Experiments of this research

[experiments/n1-networks.md](experiments/n1-networks.md): N1–N5, Docker 29.10.2 in a nested
sandbox, iptables backend, kernel 6.8.0.

## The PoC engineer's experiments on this research's assumptions

lab/025..038 ([../../lab/README.md](../../lab/README.md)), pull request #501, run on 2026-12-20 and
read on 2026-12-20: each README's front matter verdict and its Results, Verdict, Limits and
Implications sections, and the `host-run.sh` of 025, 029, 037 and 038. Stand-in hosts (privileged
containers running Docker Engine 28.0.4 or 29.10.2, iptables and nftables backends; Engine 27.5.1 in
030 only; Compose v5.8.1 in 032 and 035), kernel 6.8.0, no real host. Relayed into
[../assumptions.md](../assumptions.md) and [results.md](results.md) on 2026-12-20.
