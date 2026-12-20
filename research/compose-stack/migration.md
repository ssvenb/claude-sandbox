**Feasibility:** no assumptions

# Phased migration and rough effort

Working days for one developer who knows the code base. Inference, ±30 %. Each phase leaves a
working system. The systemd deployment stays selectable until phase 6 (as A′'s decision D7).
Phases 1–2 can reuse A′'s work where it was done (the host image, same-path mounts, the marker
check, ASM-21..24).

| # | Phase | What | Days | Rests on |
|---|---|---|---|---|
| 0 | **Prove** | Done in stand-ins (lab/025..038, 2026-12-20, [results.md](results.md)). **Left, the user's step**: run lab/025, 029, 037 and 038's `host-run.sh` on a real host (each firewall backend in use; about an hour), and hand the logs to a PoC engineer. They decide N or T; nothing below waits for them under T | (PoC, ½ day) | ASM-25, -29, -37, -38 |
| 1 | **Broker ops** | `network.create/connect/disconnect/remove/list` with the label matrix and the address range; the **read-back** of each network made (`Internal`, `EnableIPv6: false`, both modes, no IPv4 address on its bridge: lab/030, lab/037); `stack.run`; `sandbox.create`'s `networks`; `stack.restart`, `stack.status`; root-side unit tests. `/v1.41` suffices (lab/030) | 8–11 | ASM-30, ASM-31 (doable) |
| 2 | **Image, compose, root's unit** | the host image (A′'s, ASM-21); install-host.sh renders the compose file (with `rp_filter=1` per service) and the unit (`Type=oneshot`, `RemainAfterExit`, lab/035) and checks Engine ≥ 28 and `br_netfilter`, refusing `DOCKER_IGNORE_BR_NETFILTER_ERROR` (lab/029); root's nftables table for the egress network with a TCP reset and a catch-all line, installed after any `nftables.service` or firewalld and checked (lab/038), or with the bridge and forward tables where `br_netfilter` is unwanted; the forbidden-keys test of the compose file; the marker check (ASM-24) | 6–8 | ASM-35 (doable); ASM-29, ASM-37, ASM-38 (real host) |
| 3 | **Layers** | the client half and its wrappers move to L4; L5 stops importing L3; the agent and plugin code the drivers run (status commands, sign-in, `models`, `suggest`, `after_sign_in`, `forget_run`) goes behind the `jobs` executor; rule 7's exception and its test go; the delegation service out of `drivers/orchestrator` or the rule settled (D8) | 3–5 | — |
| 4 | **Transport and callers** | the server half listens per network interface (`SO_BINDTODEVICE`), maps interfaces to networks by address or MAC (at start and for networks joined later), names the caller by the ingress device alone, refuses and logs a peer outside the listener's subnet, and declares ops by principal; the client half speaks TCP (and the CLI's unix socket). N: tokens, the service key and SVC-28..32 go, the name becomes claimed. T: tokens stay on the TCP wire | 8–12 | ASM-27 (doable); ASM-28 (refuted: why the peer address is dropped) |
| 5 | **Run containers and jobs** | `run-<R>` (holder and run process), `job-<R>` (run job and executor), container ids for pids (a held connection plus a 5 s poll, lab/033), take-back with network re-attach and run-side retries (lab/032), the `jobs` executor for polling and view jobs, **the executors' sweep when idle** (lab/034; or a container per long job), `on_exit` in `job-<R>` | 10–14 | ASM-32, ASM-33 (doable); ASM-34 (refuted without the sweep) |
| 6 | **Sockets become listeners** | credproxy routes (and `forward.py` in the agent image) on box and sibling networks; delegation on box; `pass_socket` and `token_fd` → `run.start_process` and the gcp-vm broker's container; vs-code server and git-workspace's commands in their containers with sandbox-service ops | 7–10 | ASM-36 (doable) |
| 7 | **Web UI** | the front network, published port, the oauth2-proxy container, host names handed in, relays over run networks, the update via `stack.restart` | 4–6 | ASM-36 (doable; the listener bound to `front`) |
| 8 | **Spec, tests, docs** | ARCHITECTURE (on the user's word), the ~70 + ~95 IDs ([affected-ids.md](affected-ids.md)), architecture tests, acceptance tests that start a real stack | 8–12 | — |
| | **Total** | | **54–78** | |

Rounded against the gains already shared with A′ (the image, same paths, the marker): **48–71
days**, about 2.3–2.5× A′'s 20–31. Before the lab results it was 45–68: the read-back (phase 1), the
host checks and egress tables (phase 2) and the sweep (phase 5) add about 3.

**Ordering note**: phase 4 with T (tokens kept) can ship before the real-host runs are in. Switching
T to N later deletes code (tokens, the key) and adds none, so T is a safe first step. Build C4 by
ingress device alone, `rp_filter`, the peer-subnet check and the sweep under T already: they are
cheap and do not depend on the real-host runs.
