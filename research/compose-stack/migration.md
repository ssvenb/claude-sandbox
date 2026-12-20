**Feasibility:** no assumptions

# Phased migration and rough effort

Working days for one developer who knows the code base. Inference, ±30 %. Each phase leaves a
working system. The systemd deployment stays selectable until phase 6 (as A′'s decision D7).
Phases 1–2 can reuse A′'s work where it was done (the host image, same-path mounts, the marker
check, ASM-21..24).

| # | Phase | What | Days | Rests on |
|---|---|---|---|---|
| 0 | **Prove** | a PoC engineer tests ASM-25..ASM-38 under `lab/`, **the [NET] ones (ASM-25..30, ASM-37, ASM-38) first**: they decide N or T | (PoC) | all |
| 1 | **Broker ops** | `network.create/connect/disconnect/remove/list` with the label matrix and the address range; `stack.run`; `sandbox.create`'s `networks`; `stack.restart`, `stack.status`; root-side unit tests; the Engine API version for the isolated mode | 7–10 | ASM-30, ASM-31 |
| 2 | **Image, compose, root's unit** | the host image (A′'s, ASM-21); install-host.sh renders the compose file and the unit and checks Engine ≥ 28 and `br_netfilter`; root's nftables table for the egress network (ASM-38); the forbidden-keys test of the compose file; the marker check (ASM-24) | 5–7 | ASM-35, ASM-29, ASM-37, ASM-38 |
| 3 | **Layers** | the client half and its wrappers move to L4; L5 stops importing L3; the agent and plugin code the drivers run (status commands, sign-in, `models`, `suggest`, `after_sign_in`, `forget_run`) goes behind the `jobs` executor; rule 7's exception and its test go; the delegation service out of `drivers/orchestrator` or the rule settled (D8) | 3–5 | — |
| 4 | **Transport and callers** | the server half listens per network interface (`SO_BINDTODEVICE`), maps interfaces to networks, and declares ops by principal; the client half speaks TCP (and the CLI's unix socket). N: tokens, the service key and SVC-28..32 go, the name becomes claimed. T: tokens stay on the TCP wire | 8–12 | ASM-27, ASM-28 |
| 5 | **Run containers and jobs** | `run-<R>` (holder and run process), `job-<R>` (run job and executor), container ids for pids, take-back with network re-attach, the `jobs` executor for polling and view jobs, `on_exit` in `job-<R>` | 9–13 | ASM-32, ASM-33, ASM-34 |
| 6 | **Sockets become listeners** | credproxy routes (and `forward.py` in the agent image) on box and sibling networks; delegation on box; `pass_socket` and `token_fd` → `run.start_process` and the gcp-vm broker's container; vs-code server and git-workspace's commands in their containers with sandbox-service ops | 7–10 | ASM-36 |
| 7 | **Web UI** | the front network, published port, the oauth2-proxy container, host names handed in, relays over run networks, the update via `stack.restart` | 4–6 | ASM-36 |
| 8 | **Spec, tests, docs** | ARCHITECTURE (on the user's word), the ~70 + ~95 IDs ([affected-ids.md](affected-ids.md)), architecture tests, acceptance tests that start a real stack | 8–12 | — |
| | **Total** | | **51–75** | |

Rounded against the gains already shared with A′ (the image, same paths, the marker): **45–68
days**, about 2–2.5× A′'s 20–31.

**Ordering note**: phase 4 with T (tokens kept) can ship before phase 0's [NET] verdicts are in.
Switching T to N later deletes code (tokens, the key) and adds none, so T is a safe first step.
