---
tests: []
verdict: confirmed
---

# 084: from the browser to a session's own server

## Assumption

> The user's browser reaches a session container's HTTP server and WebSocket through agentgateway at a name of its own for each session, and one session's page or container cannot reach the other's, **save that a link may open the other in the tab**.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement).

## Hypothesis

A route by host name, and two rules on what the browser says of a request's origin. It fails if a's page or container gets an answer of b's.

## Criteria

- **Confirmed:** both names work, and every try from a at b is refused, but opening b in the tab, which gives a's page nothing of the answer. **This exception was added after the review of #618**: the first version said "every try", and a link was let through on purpose, as the web UI's links need it.
- **Refuted:** one gets through. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. **Three real browsers** on the host, by Playwright 1.66.1 ([browser.mjs](browser.mjs)): Chromium 161, Firefox 162, WebKit 27.2. `curl` for single headers.

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log).

| Try | Observed |
|---|---|
| `a.demo.localhost`, `b.demo.localhost` from the host and a client: page, WebSocket | each its own session |
| In each of the three browsers, a's page at its own server: `fetch`, WebSocket | work |
| The same page at b: WebSocket, three kinds of `fetch`, picture, script, frame, forms into frames and in the tab | **nothing reached b's server** (by its log) |
| The same page opens b by a link | b's page opens |
| Control, the same tries without the two rules | **all eleven kinds reached b, in all three** |
| A request with neither `Origin` nor `Sec-Fetch-Site` | passes: no browser sent such a one to b |
| a's container to b: directly, by the gateway with b's name | no connection; closed |

## Verdict

**`confirmed`**, with the exception named. Both rules are needed: Chromium sends no `Sec-Fetch-Site` with a WebSocket, only `Origin`; pictures, scripts and frames carry no `Origin`.

## Limits

A page of a can open b in the tab without a click, so a server that changes something on a plain `GET` can be made to. `http` and `.localhost` names only: browsers send `Sec-Fetch-Site` to those and to `https`, not to other `http` names. No sign-in of the user was tried (the gateway has OIDC and Basic). An earlier `policies:` entry with a target that matched nothing was **ignored without a word**; the rules now stand on the gateway's port itself.

## Implications

Our relay for demos and VS Code could go, the user's sign-in aside.
