---
tests: []
verdict: confirmed
---

# 092: the credential proxy's routes as rules of the gateway

## Assumption

> The routes that a run serves by the credential proxy can be written as configuration of agentgateway, each for its own run's containers, with the credential from a file and never in the container.

Source: task of 2027-01-02, on the user's design decision of that day ("The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."), part F.

## Hypothesis

Each field of a route has a counterpart but the providers, which are code. It fails if a run gets another's route or key, or a credential type cannot be had.

## Criteria

- **Confirmed:** two runs' route sets, generated from what `credential_proxy_serve` takes today, behave as the credential proxy's requirements say.
- **Refuted:** a boundary of theirs cannot be kept. By the task, `refuted` only after the user has answered.

The criteria are the task's. This page was written after the first runs, not before.

## Timebox

45 minutes. Used: under 30.

## Setup and versions

The [stand](../agentgateway/README.md#087-to-095): agentgateway v1.9.0, Docker 29.10.2, each container on a network of its own. 

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log). Upstreams and token servers are stand-ins over TLS. [runs.json](runs.json) has the routes in today's form, [generate.py](generate.py) (39 lines) makes the rules of it: 79 to 93 lines of JSON a route.

| Of a route today | In the gateway | |
|---|---|---|
| `upstream`, `port`, `localUrl` | a path at one name: `http://credproxy/<route>/…` in place of `http://127.0.0.1:<port>/…` | works |
| `containers`, and a run's own routes alone (SEC-15, SEC-16, CPX-07) | the caller's kind and run | works; another run's route is 404 |
| `allowMethods`, `allowPaths` by whole segments, no dot segment | rules | works; **a rule of ours is needed for `%252e%252e`** |
| `api-key`, `header` | `backendAuth.key` from a file | works; the container's own `authorization`, `x-api-key`, `api-key` are dropped |
| `oauth2-client` with an audience | `oauthClientCredentials` | works, kept and reused. It asks by form, ours by JSON |
| `gcp-service-account` | `backendAuth.gcp` from a credential file | a token was made and sent; **not tried against Google**, nor the sandbox's own identity, whose two file types its source has |
| `maxBodyBytes`, `stream`, `rewriteUrls` | `buffer`, by itself, two transformations | 413 from one byte more; events under 1 ms late; both directions and `Location` |
| A redirect elsewhere | handed back, not followed | as today |
| A changed credential | the file is watched | counts after 0.3 s, where today it is the very next request |

**Without a counterpart:**

| | Then |
|---|---|
| `auth.provider` (Claude's and Copilot's login) and its renewal (CPX-03, CPX-05) | stays a job of ours, which writes the token to a file |
| The provider's own message in the 502 (CPX-06) | lost; could be a fixed answer in the configuration |
| `accessBoundary` at Google | no setting: a job of ours, or dropped |
| Which authentications a run may name (CPX-09), no upstream on the host's loopback (CPX-10), `${VAR}` (CPX-02) | the generator's to check |
| `HTTPS_PROXY` of the run | `backendTunnel` by route; shown in [082](../082-gateway-tcp/README.md), not here |

**To guard against:**

- **One run's mistake holds up everybody.** A route whose secret file is missing makes the gateway refuse the *whole* new file. It goes on with the old one, so new runs are not taken; **and if it starts anew with that file, it does not start at all**. An unreadable file says only that a variant did not match. So the generator must check each run's part first; the gateway has `--validate-only` for it, which found both.
- **A `$` in the file is replaced from the gateway's environment**, by [page 11](../../research/alternatives/findings/11-central-gateway-design.md) (not tried here). The generator of this experiment does not escape it; a real one has to, as names and paths come from projects.
- **A deleted key goes on being used.** With the file removed, b's request still went out with the key. To take a credential away, take the route away.

## Verdict

**`confirmed`**: for the routing, the limits and the keys; making a login's token stays ours.

## Limits

Stand-ins everywhere; GitHub was the real one in [077](../077-gateway-egress/README.md), Claude's login is still open ([086](../086-gateway-claude-login/README.md), ASM-129). The project's code that names `127.0.0.1:<port>` would have to name the gateway.

## Implications

`proxy.py`'s data plane, `forward.py` and `credential-proxy.sh` can go. The providers, their renewal, the checks at `serve` and a writer of files remain.
