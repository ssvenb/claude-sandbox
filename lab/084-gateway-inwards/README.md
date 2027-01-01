---
tests: []
verdict: confirmed
---

# 084: from the browser to a session's own server

## Assumption

> The user's browser reaches a session container's HTTP server and WebSocket through agentgateway at a name of its own for each session, and one session's page or container cannot reach the other's.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement).

## Hypothesis

A route by host name, and two rules on what the browser says of a request's origin. It fails if a's page or container gets an answer of b's.

## Criteria

- **Confirmed:** both names work, and every try from a at b is refused.
- **Refuted:** one gets through. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. `curl` and Node's WebSocket client stand for the browser.

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log).

| Try | Observed |
|---|---|
| `a.demo.localhost`, `b.demo.localhost` from the host and a client: page, WebSocket | each its own session |
| b's WebSocket opened by a page of a; a form; an embedded picture | 403 |
| b's WebSocket by b's own page; a link to b followed | 101; 200 |
| a's container to b: directly, by the gateway with b's name | no connection; closed |

## Verdict

**`confirmed`**.

## Limits

**No real browser**: the headers `Origin` and `Sec-Fetch-Site` were written by hand as browsers send them. No sign-in of the user was tried (the gateway has OIDC and Basic). An earlier `policies:` entry with a target that matched nothing was **ignored without a word**; the rules now stand on the gateway's port itself.

## Implications

Our relay for demos and VS Code could go, the user's sign-in aside.
