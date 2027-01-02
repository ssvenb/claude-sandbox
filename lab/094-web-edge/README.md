---
tests: []
verdict: confirmed
---

# 094: the web edge

## Assumption

> With the web server and the web driver on a network of their own, the web driver reaches the services through the gateway, and the user's browser reaches a session's demo and editor by the web server and the gateway, with no driver on a session's network.

Source: task of 2027-01-02, on the user's design decision of that day ("The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."), part H.

## Hypothesis

The web server needs one decision: a session's name goes to the gateway, everything else to the web driver. It fails if the browser misses one, or the web server or a session gets further.

## Criteria

- **Confirmed:** a real browser has all pages, streams and WebSockets; the web server gets no op of a service, and a session nothing of the edge.
- **Refuted:** one of these does not hold. By the task, `refuted` only after the user has answered.

The criteria are the task's. This page was written after the first runs, not before.

## Timebox

45 minutes. Used: under 30.

## Setup and versions

The [stand](../agentgateway/README.md#087-to-095): agentgateway v1.9.0, Docker 29.10.2, each container on a network of its own. 

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log). Chromium by Playwright 1.66.1, nginx 1.29.

| | Observed |
|---|---|
| The browser at the web UI: page, a call, a stream | works; the service was told `driver` |
| … at `demo-a`, `editor-a`, `demo-b`: page and WebSocket | each its own |
| A page of `demo-a` at `demo-b` and at `editor-a`: `fetch`, `no-cors`, WebSocket | nothing reached them |
| The web server at the services' ops, also as `x-caller: driver` | 403; at any address of theirs no connection |
| The web driver at a session's page | closed: that port is the web server's alone |
| A session at the web server, the web driver, another's page, the ops | nothing |
| Members of each session's network | its container and the gateway |

**Lines:** 30, and 12 of nginx's. A container with a page adds one.

## Verdict

**`confirmed`**: no driver is on a session's network any more.

## Limits

Demo and editor are stand-ins, no VS Code. No sign-in was in front; as it stands before the web server, the gateway does not see it. Chromium alone: [084](../084-gateway-inwards/README.md) had three browsers with the same two rules. `http` and `.localhost` names.

## Implications

The web driver's relay for demos and editors can go, with the secret that an editor asks for. What a page of a session may ask of the web UI itself stays the web driver's check.
