---
tests: []
verdict: confirmed
---

# 085: a restart of the gateway while sessions run

## Assumption

> Sessions outlive a restart of agentgateway: their containers go on, every way through it works again without a change in them, and it can be replaced without ending open connections.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement); it asks "what ends, what goes on, how long it is away", and SVC-38 that a run outlives a restart of every service.

## Hypothesis

A restart ends what is open, and a second gateway under the same name can take over. It fails if a session has to be started anew.

## Criteria

- **Confirmed:** after each kind of restart all five ways answer again, and there is a way that ends no connection.
- **Refuted:** a way stays broken until the session is restarted. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. One gateway with the egress, a service by path, TCP, MCP and the way inwards together (18 lines).

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log).

| | Open connections | New requests fail for |
|---|---|---|
| `docker restart -t 3` | end when it stops | 3.9 s: 3 s of them waiting for the open ones |
| SIGKILL, `docker start` | end | 1.0 s |
| A second gateway beside it under the same name, then the first told to stop, as configured | the download finished; **the WebSocket was cut** when the download was done and the old gateway left; the tunnel was as long as the download and just finished | none failed |
| **The same whole, with `connectionMinTerminationDeadline: 15s`** | **all three finished** | **none failed** |

After each, all five ways answered, **the MCP session of before among them**.

**What the first one waits for when told to stop** (each kind alone):

| | By default | With `connectionMinTerminationDeadline: 12s` |
|---|---|---|
| A download | finished | finished |
| A tunnel, a WebSocket | **cut after 0.3 s** | finished |

## Verdict

**`confirmed`**: a planned change need not end anything. A crash ends what is open, for about a second.

## Limits

The minimum is a fixed time: the old gateway stays that long even if nothing is open. The 15 s handover ended with connections of 8 s; an `ssh` session of hours needs a minimum of hours. Each gateway has an address of its own; where the identity is the session's address, that does not matter. Measured with one session.

## Implications

SVC-38 can hold: start the new one beside the old, give the old one hours. Unlike OpenShell's gateway ([052](../052-gateway-restarts/README.md)), a restart does not stop the sessions.
