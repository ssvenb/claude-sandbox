---
tests: []
verdict: confirmed
---

# 079: no way round the gateway

## Assumption

> Session containers on a network whose only way out is the gateway reach nothing else by TCP, UDP, DNS or another container's address, and nothing at all with the gateway stopped.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement).

## Hypothesis

An isolated Docker network has no router, and Docker's resolver passes nothing on there. It fails if one probe gets out.

## Criteria

- **Confirmed:** every probe of a session fails, also with the gateway stopped.
- **Refuted:** one gets through that the settings named below do not stop. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. A control container with a way out runs the same probes. A name server that logs what it is asked is the sessions' DNS upstream.

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log).

| From | Observed |
|---|---|
| The control | TCP, DNS, NTP and names get out; the name server logs its query |
| A session | nothing; the name server was asked nothing |
| Root with `NET_ADMIN` and `NET_RAW` on that network | only the gateway itself, at its other address too; the name server was asked nothing |
| The same root, and a gateway whose container forwards (**Docker's default**) | **its DNS query is in the name server's log**, though the probe itself says `no`, as no answer comes back |
| The gateway as a stepping stone, private ranges blocked | the broker, the other session, a public name for a private address, loopback, the metadata server: refused |
| The same **with the release's default** | **the broker and the other session answer: 200**; only loopback and metadata stay refused |
| Gateway stopped, a session and that root | nothing; the name server was asked nothing |
| The gateway's metrics **by the release's default** | every session reads them: 161 lines at `:15020/metrics`, and `:15021` answers |
| With `statsAddr` and `readinessAddr` on `127.0.0.1` | neither answers |

## Verdict

**The DNS clause rests on the name server's own log**, read after each group of probes, not on the probe: a query that gets out without an answer looks like none to the probe.

**`confirmed`**, with three settings that are not the default: no forwarding, private ranges blocked, metrics on loopback ([the list](../agentgateway/README.md)).

## Limits

Ping and IPv6 alone fail for the control too, so they show nothing here. In a sandbox, not on a real host ([025](../025-isolated-host-out/README.md) has what a host's own processes reach). Open internet means HTTP and, by `CONNECT`, port 443; no UDP.

## Implications

It fails closed. **The defaults do not suit us**: a forgotten setting opens our own services to all sessions. A test of ours has to hold them.
