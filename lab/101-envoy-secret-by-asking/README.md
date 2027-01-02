---
tests: []
verdict: confirmed
---

# 101: secrets by asking a service (ext_authz), not from a file

## Assumption

> With its external authorization filter (ext_authz) Envoy gets the secret header of a secret route from a service of ours for each request, and no secret is in Envoy's files.

Source: the task of 2027-01-02 (second assignment), F. It builds on [098](../098-envoy-secret-routes/README.md) (C: the secret in a file).

## Hypothesis

`ext_authz` (HTTP, stable, robust to untrusted downstream and upstream) calls a tokens stand-in for each request; the caller and route it is told are set by Envoy per cable, not by the client; the secret comes back in a header that `allowed_upstream_headers` copies to the upstream and the client never sees; `failure_mode_allow: false` refuses when the service fails. It fails if the secret reaches the client, the client can forge the caller, or a failing service lets a request through without the secret.

## Criteria (from the task)

Confirmed if: the caller/route told to the service are Envoy's own whatever the client sends; the client never sees the secret or anything the service answers; a changed secret counts for the next request while a stream goes on; service down/slow/nonsense → refused, never sent on without the secret or with an old one; methods/paths are still checked by Envoy before the service is asked; added latency under 5 ms median.

## Timebox

120 minutes. Used: about 90.

## Setup and versions

- Envoy v1.40.2 by digest; the TLS upstream, CA and route shape reused from [098](../098-envoy-secret-routes/README.md).
- `ext_authz` with `http_service` → cluster `tokens` ([tokens.py](tokens.py), a stand-in that answers by `(x-caller, x-route)` from a file it re-reads each call; `MODE` = normal / down / slow / nonsense). `failure_mode_allow: false`, `status_on_error: 503`, `server_uri.timeout: 2s`, `clear_route_cache: true`. Per-cable `headers_to_add` set `x-caller`; `allowed_upstream_headers: [authorization]`.
- **Two cables**, `callerA` and `callerB`, each its own filter chain. The catch-all 403 route has `ext_authz` **disabled** per-route. Config: [gen.py](gen.py), [config/bootstrap.json](config/bootstrap.json).

## How to run

`./run.sh` (about 90 s, incl. the latency run). Raw: [results/run.log](results/run.log).

## Results

| The task's point | Observed |
|---|---|
| Caller/route told to the service are **Envoy's own** | from cable A (client sent `x-caller: callerB`, `x-route: other`): the service was told **caller=callerA, route=demo**, and the client's `x-caller` did **not** reach it; cable B → callerB. Each cable's upstream got **its own** secret (`SEC-A-*`, `SEC-B-*`) |
| The client never sees the secret or anything the service answers | the client's answer (body + headers) carried no secret and nothing from the authz response |
| Methods/paths **checked by Envoy before the service is asked** | `PUT`→403, `GET /v1/secret`→403, escaped slash→400, with **0** authz-service calls for those three |
| A changed secret counts for the **next** request, a stream goes on | after the file changed, the next request used the new `SEC-A-2`; an in-flight stream grew unbroken |
| Service **down** | → 503 |
| Service **slow (10 s)** | → 503 after ~2.1 s (the ext_authz timeout) |
| Service **nonsense** (200, no secret header) | → 503; **0** requests reached the upstream during down/slow/nonsense |
| Added latency (20 × 10 req/s, n=1000) | through the gateway with an ext_authz call on **every** request: **median 2.09 ms, p95 5.14 ms** |
| The secret in no log | neither Envoy's nor the tokens service's log carried it |

## Verdict

**Confirmed**, with one design note below. ext_authz (stable) delivers the secret per request with no secret in any Envoy file, the caller cannot be forged, and a failing service fails closed.

## The smallest configuration, and the one design note

- The secret header (`authorization`) must **not** be in `request_headers_to_remove` (same trap as C).
- **Failing closed needed two settings together:** `failure_mode_allow: false` (covers down/slow/5xx), **and** `clear_route_cache: true` with the upstream routes gated on `authorization` being present. Without the gate, a service that answered 2xx **without** the secret header let the request reach the upstream bare. With the gate, such a request falls to a 503 route.
- **Residual:** the present-match gate closes the nonsense case for a client that sends no credential (the sandbox's case — SEC-09 keeps credentials out of the container). A malicious client that sends its **own** `Authorization` could satisfy the gate if the service also misbehaves (2xx, no header), because nothing stable strips the client's header **before** ext_authz. Stripping it first would need Lua or the alpha header filters. **The file approach (C) has no such failure mode**: the secret is in the file or the route is a 503 stub.

## Compared with C (the secret in a file)

| | C: file (098) | F: ext_authz (this) |
|---|---|---|
| Config size | secret + headers in the RDS file (one `request_headers_to_add`) | an `ext_authz` filter, a `tokens` cluster, and the present-match gate routes — larger |
| Where the secret can be read | in Envoy's route file on disk; **and in Envoy's log if that file ever fails to parse** | **nowhere in Envoy** — only in the tokens service's answer, in flight |
| A change takes effect | within ~1–2 s (file reload), for connections yet to start | the **very next** request (the service is asked each time) |
| What fails when | no valid secret → 503 by the written stub; fails closed by construction | down/slow/5xx → 503; **a 2xx-without-secret bug needs the gate**, and a client that smuggles its own Authorization is the residual above |
| Cost per request | none beyond routing | one local round-trip to the tokens service (here ~2 ms median all-in) |
| Load on the tokens service | one write when the secret rotates | one call per request |

## Recommendation

**Prefer the file approach (C) as the default**, and keep ext_authz (F) for routes whose secret must never rest in a file or whose token is too short-lived to write. C is smaller, fails closed by construction, and costs nothing per request; its one risk — the secret in a rejected config file's log line — is removed by having the tokens service validate every file it writes (and is a risk the gateway's own file-writing must handle anyway). F's strength is that **no secret is ever in an Envoy file**; its cost is a per-request round-trip and a subtler fail-closed story.

## Limits

- `iptables` backend, one run. The latency baseline (direct TLS per request) was not comparable (Envoy pools upstream connections; Python does not), so only the absolute gateway latency is reported; experiment E (100) measures added latency rigorously.
- "nonsense" was one form (2xx, no header). A service returning a **wrong** secret is indistinguishable from a right one to Envoy, by design — that is the upstream's to reject.
