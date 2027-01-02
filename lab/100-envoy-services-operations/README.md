---
tests: []
verdict: confirmed
---

# 100: services and operations

## Assumption

> Envoy can allow or refuse each operation of a service by its path, and tell the service who calls.

Source: the task of 2027-01-02, E. It is what [GATE-07](../../src/services/gateway/spec/REQUIREMENTS.md), [SEC-164](../../spec/SECURITY.md#who-may-reach-what) and [SEC-103](../../spec/SECURITY.md#who-may-reach-what) rest on.

## Hypothesis

A filter chain per cable injects `x-caller` with `OVERWRITE` (so the service is told Envoy's caller, not the client's); the route table lists each allowed operation as a path, everything else is a local 403. WebSocket and large bodies pass; the raw listener carries bulk at line rate. It fails if an unlisted op is served, a forged caller header survives, an upgrade or a large body breaks, latency is high, or the raw path is slow.

## Criteria (from the task)

Show: an unlisted operation → 403; a caller's own copy of the caller header is replaced; a WebSocket terminal and a 64 MiB upload work. Measure: added latency under 2 ms median, and 1 GiB through a raw connection under 10 s.

## Timebox

120 minutes. Used: about 60.

## Setup and versions

- Envoy v1.40.2 by digest; uid 1000, no capability, read-only root, two workers, no admin interface.
- Client cable (`callerA`) + trusted network with one service `svc` ([svc.py](../envoy-gateway/svc.py): ops, `/ws`, a raw echo on 9000). Envoy on both.
- Config ([gen.py](gen.py)): per-cable HCM, `request_headers_to_add x-caller` (`OVERWRITE`), allowed ops `path_separated_prefix` → `svc`, catch-all → 403; `upgrade_configs: websocket`; a raw `:9000` listener `tcp_proxy` → `svc:9000`.
- [lat.py](lat.py) (one keep-alive connection, 2000 requests), [wsterm.py](wsterm.py), [raw1g.py](raw1g.py).
- Docker 29.10.2 (`iptables`), kernel 6.8.0-163, this engineer's sandbox (a stand-in host).

## How to run

`./run.sh` (about a minute). Raw: [results/run.log](results/run.log).

## Results

| The task's point | Observed |
|---|---|
| An operation not listed gives 403 | `/v1/delete`, `/admin` → **403**; `/v1/run/../secret` → **403** (normalized, then denied); allowed ops `/v1/run`, `/v1/status`, `/upload` → 200; `/ws` → 400, i.e. **reached the service** (its non-WS-handshake reply), not Envoy's 403 |
| The caller's own copy of the caller header is replaced | client sent `x-caller: forged-by-client`; **the service saw `x-caller: callerA`** |
| A WebSocket terminal works | `/ws` upgrade, lines sent and echoed back, `WS terminal OK` |
| A 64 MiB upload works | `POST /upload` of 67108864 bytes → 200, the service counted `body: 67108864`, with `x-caller: callerA` |
| Added latency (2000 requests, one keep-alive connection) | via the gateway **median 0.419 ms**; direct to svc median 0.197 ms; **added ≈ 0.222 ms** (goal < 2 ms) |
| 1 GiB through a raw connection | **1024 MiB echoed in 1.48 s = 692 MiB/s** (goal < 10 s) |

## Verdict

**Confirmed.** Envoy allows/refuses each operation by path, replaces the caller's own `x-caller` with the cable's identity, carries a WebSocket and a 64 MiB upload, adds ~0.2 ms at the median, and moves 1 GiB over a raw connection in 1.5 s.

## The smallest configuration

- Per-cable filter chain (matched by `direct_source_prefix_ranges`) with `request_headers_to_add x-caller` (`OVERWRITE_IF_EXISTS_OR_ADD`) — no `request_headers_to_remove` needed, OVERWRITE replaces the client's value.
- Route table = one `path_separated_prefix` per allowed op → the service cluster; a final catch-all → `direct_response` 403.
- `upgrade_configs: [{upgrade_type: websocket}]` for the terminal; a `tcp_proxy` listener for the raw channel.

## Limits

- `iptables` backend; one run. Latency is on one host (loopback-class); on a real host add the network RTT, but the gateway's **added** processing (~0.2 ms) is what this measures, and a real-host RTT dominates equally for direct and via-gateway.
- `x-caller` is trusted by the service because the gateway sets it and [096](../096-envoy-identity-by-cable/README.md) shows the cable cannot be spoofed. A service that keeps its own caller list (a second wall) can still compare against it.
- The raw throughput is Envoy `tcp_proxy` echo on one host; it shows Envoy is not the bottleneck (692 MiB/s), not a network's real rate.

## Implications

- **GATE-07 and SEC-164 hold:** per-operation allow/deny by path, and the caller named by the gateway in place of the client's own header.
- The per-op route table is generated from what each service already declares (the same data the handshake used today), so no new source of truth.
