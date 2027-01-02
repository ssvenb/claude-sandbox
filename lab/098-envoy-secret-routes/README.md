---
tests: []
verdict: confirmed
---

# 098: secret routes (the secret in a file)

## Assumption

> For `http://<route>.gateway` Envoy sends the request to the one upstream over checked TLS, with a secret header from a file, without the credential injector (alpha).

Source: the task of 2027-01-02, C. It is what [GATE-09](../../src/services/gateway/spec/REQUIREMENTS.md), [UPX-16](../../src/services/gateway/spec/REQUIREMENTS.md), [UPX-19](../../src/services/gateway/spec/REQUIREMENTS.md), [UPX-21](../../src/services/gateway/spec/REQUIREMENTS.md), [UPX-34](../../src/services/gateway/spec/REQUIREMENTS.md) and [CPX-11](../../src/services/gateway/spec/REQUIREMENTS.md) rest on.

## Hypothesis

The secret is a `request_headers_to_add` value (`OVERWRITE_IF_EXISTS_OR_ADD`) in the route's RDS file; the upstream is one TLS cluster with the CA and the SAN checked; path normalization and method/path matching are Envoy's own; no valid secret is a `direct_response` 503. It fails if the secret leaks, the client's own headers get through, the path checks can be evaded, or a stream is cut before 600 s.

## Criteria (from the task)

Confirmed if: the client's Authorization and Host do not get through; methods/paths outside the lists give 403; `..`, `//`, escaped slashes cannot get around the paths; the secret is replaced mid-stream without ending it; no valid secret gives 503; a 590 s-silent stream survives; all of it works through an outbound HTTP proxy; and the secret is in no log and no answer.

## Timebox

120 minutes. Used: about 90 (plus a 10-minute silent-stream run).

## Setup and versions

- Envoy v1.40.2 by digest ([stand.sh](../envoy-gateway/stand.sh)): uid 1000, no capability, read-only root, no admin interface. Router with `suppress_envoy_headers`.
- One HTTP listener; `normalize_path`, `merge_slashes`, `path_with_escaped_slashes_action: REJECT_REQUEST`; `stream_idle_timeout: 700s`, route `timeout: 0s`. RDS from [config/bootstrap.json](config/bootstrap.json), the route file from [gen.py](gen.py).
- Upstream `api` ([up.py](up.py)): TLS on 443 with a cert signed by a throwaway CA ([certs/](certs), SAN `api.internal`); it logs to its own stdout what it received and returns a body that reflects no header. A second `badapi` with a **self-signed** cert tests TLS verification.
- Docker 29.10.2 (`iptables`), kernel 6.8.0-163, this engineer's sandbox (a stand-in host).

## How to run

`./run.sh` (about a minute); `./silence.sh` for the 590 s stream (about 10 minutes, reuses the stand). Raw: [results/run.log](results/run.log), [results/silence.log](results/silence.log).

## Results

| The task's point | Observed |
|---|---|
| Sends to the one upstream over **checked TLS** with the secret from the file | `GET /v1/data` → 200; upstream saw `Authorization: Bearer <secret>` and `Host: api.internal` |
| The client's own **Authorization** and **Host** do not get through | upstream's Authorization **==** the route's secret, the client's `CLIENT-TOKEN` gone; Host rewritten to `api.internal`; the client's `X-Secret` did **not** reach the upstream |
| Methods/paths outside the lists give **403** (UPX-16) | `PUT`, `DELETE` → 403; `GET /v1/secret`, `GET /other` → 403; `GET`/`POST` on `/v1/data`,`/v1/items` → 200 |
| `.`, `..`, `//` and escaped slashes (UPX-19) | `/v1/data/../../v1/secret` → 403 (normalized then denied); `/v1//data` → 200 (merged); `/v1/./secret` → 403; `%2F`/`%2f` escaped slash → **400** |
| No valid secret → **503** (UPX-34) | secret `null` → 503 on an allowed and a denied path; secret back → 200 |
| A redirect handed back as is, not followed (UPX-21) | upstream 302 → client gets **302** with the `Location` unchanged |
| The secret is **replaced mid-stream** without ending it (CPX-11) | a stream grew 8 → 19 → 27 lines across a secret rotation, unbroken; the next request carried the **new** secret |
| A **590 s-silent** stream survives (CPX-11) | connected through 590 s with 0 bytes, delivered at ~592 s, **HTTP 200**, no idle-timeout logged |
| Works through an **outbound HTTP proxy** | the gateway in proxy-form (`curl -x`): `GET` → 200, `PUT` → 403, traversal → 403 — identical to origin-form |
| The secret in **no answer and no log** | no client body/header carried it; Envoy's log (128 lines at `-l info`) carried neither secret |

## Verdict

**Confirmed.** Every point of C holds with a file-borne secret and only stable, untrusted-robust extensions; the credential injector (alpha) was not used.

## The smallest configuration

- A TLS `UpstreamTlsContext` with `sni`, `trusted_ca` and `match_typed_subject_alt_names` (SAN checked) — a bad cert gave 503.
- RDS per route: `request_headers_to_add` (`OVERWRITE`) for the secret, `host_rewrite_literal` for Host, `request_headers_to_remove` for the **other** credential headers. **The secret header must not be in `request_headers_to_remove`** — Envoy applies removes after adds, which silently deleted the injected secret until this was fixed.
- HCM: `normalize_path`, `merge_slashes`, `path_with_escaped_slashes_action: REJECT_REQUEST`, `stream_idle_timeout: 700s`; route `timeout: 0s`.
- No valid secret: the whole vhost answers `direct_response` 503.

## Limits

- `iptables` backend only. One run of each case; one 590 s run.
- The "outbound HTTP proxy" shown is the gateway accepting proxy-form (absolute-URI) requests — the agent's tools with `HTTP_PROXY` pointing at the gateway, which G relies on. The other sense (Envoy egressing to the upstream **through** a forward proxy) needs the `http_11_proxy` transport socket, which is **alpha** and so barred by GATE-04; see [101](../101-envoy-secret-by-asking/README.md) and the handover.
- The secret is a throwaway `S3CR3T-<time>`.

## Implications

- **GATE-09, UPX-16, UPX-19, UPX-21, UPX-34 and CPX-11 are all met** from files, no alpha extension.
- **A config file that fails to parse is logged head-first by Envoy** (seen in [096](../096-envoy-identity-by-cable/README.md)). Since the secret lives in the route file, the tokens service **must never write a malformed route file**, or the secret could land in Envoy's log. This is the sharpest difference from the ext_authz approach ([101](../101-envoy-secret-by-asking/README.md)), where no secret is in any file.
- `stream_idle_timeout` must be set above 600 s (default is 300 s, which would cut CPX-11's stream); route `timeout` must be 0.
