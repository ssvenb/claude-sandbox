---
tests: []
verdict: confirmed
---

# 087: a service without any security code

## Assumption

> A service that checks nothing is safe behind agentgateway: the gateway tells it who calls, whatever the client wrote, and lets each op through only to the kind of caller it names and, for a run's op, only about the caller's own run.

Source: task of 2027-01-02, on the user's design decision of that day ("The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."), part A.

## Hypothesis

A table from address to caller, and one rule over all ops, are enough. It fails if a caller gets an op it is not named for, passes for another, or reaches the service round the gateway.

## Criteria

- **Confirmed:** every cell of callers × ops is as declared, no forged request passes, and no caller opens a connection to the service itself.
- **Refuted:** one does. By the task, `refuted` only after the user has answered.

The criteria are the task's. This page was written after the first runs, not before.

## Timebox

45 minutes. Used: under 30.

## Setup and versions

The [stand](../agentgateway/README.md#087-to-095): agentgateway v1.9.0, Docker 29.10.2, each container on a network of its own. 

## How to run

`./run.sh` (about 40 s); `./quiet.sh 20` for the 20 minutes of silence, beside it.

## Results

Raw: [results/run.log](results/run.log), [results/quiet.log](results/quiet.log) (the 20 minutes of silence); the same on a real host: [095's](../095-real-host/results/087-on-the-vm.log).

| Tried | Observed |
|---|---|
| Five callers × nine ops (plain, a run's, streams, tunnels) | each as declared; a container the table does not name gets nothing |
| Run b's executor as the driver or as run a, in 35 ways: headers, `Connection: x-caller`, PROXY protocol, path spellings, smuggling, HTTP/1.0 and 2 | none passes. The service saw `executor@b` alone |
| The same with the rules taken out | the forged `x-caller` is still replaced, and for an unknown address removed |
| The service's address, the gateway's other addresses, another caller's | no connection |
| A stream | each event under 2 ms late; whoever hangs up, or is killed, the service hears of it at its next write |
| A tunnel (`Upgrade`) | 20 MB there and back unchanged in under 0.2 s; one side's end of sending is passed on and the other goes on (SVC-87) |
| 20 minutes without a word | stream and tunnel still there |
| A new run | **one line of data for each container, no rule**; counts after about 0.3 s, the driver's stream goes on |
| Time for an op | 0.33 ms, against 0.15 ms at the service itself |

**Lines:** 33 in all. Of them one for each op (6) and one for each container (4); the rest is the same for any number of both. In a service of ours the op's callers are declared already, so the table of ops can be generated from there.

## Verdict

**`confirmed`**: with the container as the caller (see the limits).

## Limits

- **The caller is the container.** Today a run's executor container speaks with several keys (`executor@R`, `plugin:<n>@R`, `agent:<n>@R`); so do the stack's executor and a run's own container (`driver`, `holder@<session>`). The gateway sees one caller in each. Which plugin asks is then a statement in the request. **Open decision of the user's**, [2 in the list](../agentgateway/README.md#decisions).
- A rule that needs the service's own state is not the gateway's: that a run is open (SVC-31), that a session is the asking lead's own. That stays in the services.
- `%252e%252e` in a path reaches the service as it is, so the service must not decode twice (as in [080](../080-gateway-path-per-session/README.md)).
- The address is trusted. That root in a container cannot take another's was shown in [078](../078-gateway-who-calls/README.md), not again here, and with strict `rp_filter` it is ASM-131, `untested`.
- The service is a stand-in with six ops, not one of ours.

## Implications

The handshake, the keys and the check of an op's callers can go. What is to be written is the HTTP form of the ops and the generator of the two tables.
