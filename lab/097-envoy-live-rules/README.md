---
tests: []
verdict: confirmed
---

# 097: changing the rules while Envoy runs

## Assumption

> A changed file takes effect within 2 s, and every connection that the change does not concern stays open.

Source: the task of 2027-01-02, B. It is what [GATE-02](../../src/services/gateway/spec/REQUIREMENTS.md) and [GATE-03](../../src/services/gateway/spec/REQUIREMENTS.md) rest on.

## Hypothesis

Envoy reads its listeners and route tables from files (LDS and RDS from a filesystem `path_config_source`). A rename of a file is picked up within about a second; a changed route table is swapped without touching connections; removing a run's filter chains drains only those; a file that does not parse is refused and the old one stays. It fails if an unrelated connection ends, a removed run's connections linger past 10 s, or a broken file takes the rules down.

## Criteria (from the task)

- **Confirmed:** no unrelated connection ends, a removed run's connections end within 10 s, a wrong file leaves the old rules in force, and a change is live within 2 s.
- Also report Envoy's memory and its idle CPU.

## Timebox

120 minutes. Used: about 70.

## Setup and versions

- Envoy v1.40.2 by digest ([stand.sh](../envoy-gateway/stand.sh)): uid 1000, no capability, read-only root, `--drain-time-s 5`, two workers, no admin interface.
- **20 runs × 4 cables = 80 cables**, each an isolated `/28` as the broker makes them; Envoy on all 80 plus a trusted network (the one `hub` service) and a way out. Each cable has one client ([holder.py](holder.py)) holding three connections at once: a WebSocket, a streamed HTTP answer, and a raw TCP connection — **240 connections**.
- The config is generated as **JSON** ([gen.py](gen.py), [state.py](state.py)): one HTTP listener (`:80`) with a filter chain per cable matched by `direct_source_prefix_ranges`, one RDS file per cable, one raw listener (`:5432`). A "rule change" rewrites a cable's RDS file (allow → `direct_response` 403); a "run removal" drops its four filter chains; "attach a cable" is a `docker network connect` to Envoy plus a new chain.
- Docker 29.10.2 (`iptables`), kernel 6.8.0-163, in this engineer's Sysbox sandbox (a stand-in host).

## How to run

`./run.sh` (about 3 minutes; heavy). `SMALL=1 ./run.sh` for 3×2. Raw: [results/run.log](results/run.log).

## Results

```
idle (no clients):                 cpu 0.15%  mem 19.59 MiB
240 connections open (80 cables):  cpu 3.13%  mem 30.46 MiB
final, settled:                    cpu 3.07%  mem 32.12 MiB
```

| The task's claim | Observed |
|---|---|
| A change is live within 2 s | **50 changes of one run's rules: all 50 took effect, largest lag 0.13 s** |
| Unrelated connections stay open | during the 50 changes: **0** unrelated closes; when a run was removed: **0**; on a broken file: **0** |
| A removed run's connections end within 10 s | with the rules removed first (the [096](../096-envoy-identity-by-cable/README.md) order, cable left attached): the stream and the raw connection closed within the drain time; **see the limit** |
| A wrong file leaves the old rules in force | a broken `listeners.json` → **1** config-update failure logged, the last run **still reachable (200)**, no connection dropped |
| Attach a new cable while Envoy runs | reachable **0.16 s** after its chain was written; its client's three connections all opened, **no Envoy restart** |
| Memory | **~20 MiB idle, ~32 MiB with 80 cables and 240 connections** |
| Idle CPU | **0.15 %** (two workers, nothing flowing) |

The new cable needed no restart because Envoy binds `0.0.0.0`; a `docker network connect` gives it the interface, and the filter chain is added by a file change.

## Verdict

**Confirmed.** A file change is live far inside 2 s (≤0.13 s here), unrelated connections never dropped across 50 rule changes, a run removal and a broken file, and a broken file left the old rules serving. Memory is small and idle CPU negligible.

## Limit on "within 10 s"

When the run's cable is torn off **at the same moment** as its rules (the first, naive order), the client held a dead connection until its own read timed out — **11.1 s** in one run, past the 10 s goal. With the [096](../096-envoy-identity-by-cable/README.md) order — drop the rules, let Envoy close the connections, then remove the cable — the HTTP/stream connection is closed by the HTTP connection manager within the drain time. **The raw TCP connection is the catch:** `tcp_proxy` is **not** in Envoy's list of filters that drain gracefully (only Redis, Mongo, Thrift and the HTTP connection manager are). A raw connection on a removed filter chain is closed when the chain is destroyed, but a client that the gateway does not actively reset learns of it only by its own timeout. So "within 10 s" holds for the HTTP-borne connections and for `tcp_proxy` **only if** the sessions service removes the rules and lets the drain time pass before it pulls the cable; pulling the cable first leaves the client waiting.

## Implications

- **GATE-02 and GATE-03 hold** with files on disk (LDS + RDS from `path_config_source`, no xDS server, no admin interface), which keeps GATE-05 too.
- The generator must emit **JSON**: a cable literally named by a YAML-significant token (`y`, `no`) is misread by YAML (seen in [096](../096-envoy-identity-by-cable/README.md)).
- A changed **route** (who may reach what) is an RDS swap: graceful, no connection touched. Adding/removing a **run** changes the listener's filter chains: only the removed chains drain. Keep every other listener attribute unchanged, or the whole listener drains (Envoy's rule: any global listener-attribute change drains all chains).
- For a run removal to respect "within 10 s" for raw TCP, pair it with the [096](../096-envoy-identity-by-cable/README.md) removal order.
