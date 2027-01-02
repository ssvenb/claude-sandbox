---
tests: []
verdict: confirmed
---

# 088: our own wire through the gateway, for comparison

## Assumption

> Where the services keep their own wire and the gateway passes it on as TCP, the gateway can decide on a connection by its caller, but not on an op, and can hand the caller's name to the service only as a port.

Source: task of 2027-01-02, on the user's design decision of that day ("The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."), part B; no verdict on the design hangs on it.

## Hypothesis

The gateway cannot read the wire and adds nothing to it. It fails if the gateway tells two ops apart, or the service gets the caller's name from it in another way.

## Criteria

- **Confirmed:** ops of an allowed caller all pass the gateway, and of three ways to hand the name over only the port does.
- **Refuted:** another way does. By the task, `refuted` only after the user has answered.

The criteria are the task's. This page was written after the first runs, not before.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md#087-to-095): agentgateway v1.9.0, Docker 29.10.2, each container on a network of its own. 

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log). `theirs/` holds `wire.py` and `sealed.py` of `src/services/interface` unchanged.

| | Observed |
|---|---|
| Our handshake through the gateway | works; a caller the rule does not name is cut off |
| An op the caller may not call | passes the gateway; **the service itself refuses it**, by its key |
| The driver's key in the executor's hands | passes: the gateway sees a connection of the executor's, the service the driver |
| Without the key: what the service gets | the client's bytes alone, from the gateway's address |
| PROXY protocol | the gateway **accepts** it and has no setting to send it ([schema.txt](results/schema.txt), and its source) |
| The name as a header of a `CONNECT` to the service | not sent, though the setting is taken without a word |
| **The name as a port of the service's** | works: one line for each caller, and the service listens on a port for each |

| Against [087](../087-service-without-security/README.md) | Keeping the wire | HTTP |
|---|---|---|
| The gateway decides on | the connection | each op, and the run |
| Who calls | by our key as today, or a port for each caller | a header |
| Security code in the services | stays: the handshake, or else the ops by port | goes |
| To be written | nothing, or a listener for each caller | the HTTP form of the ops |

## Verdict

**`confirmed`**: keeping the wire keeps the security code.

## Limits

Our own two modules, but a small service on them, not the real server half. 24 lines of configuration.

## Implications

The cheaper form of the design is not to be had this way: with the wire kept, the gateway adds a wall round the services, and replaces nothing in them.
