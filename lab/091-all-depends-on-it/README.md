---
tests: []
verdict: confirmed
---

# 091: everything internal depends on the gateway

## Assumption

> With agentgateway stopped nothing reaches anything, and a second one takes over on all networks without a failed new call, while what is open goes on until a time set beforehand.

Source: task of 2027-01-02, on the user's design decision of that day ("The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."), part E.

## Hypothesis

Fail closed follows from the networks, the handover from Docker's names. It fails if something passes with the gateway stopped, or new calls fail in a handover.

## Criteria

- **Confirmed:** no connection with the gateway stopped; no failed call in the handover.
- **Refuted:** one of these does not hold. By the task, `refuted` only after the user has answered.

The criteria are the task's. This page was written after the first runs, not before.

## Timebox

45 minutes. Used: under 30.

## Setup and versions

The [stand](../agentgateway/README.md#087-to-095): agentgateway v1.9.0, Docker 29.10.2, each container on a network of its own. 

## How to run

`./run.sh` (about 80 s: the waits are what is measured).

## Results

Raw: [results/run.log](results/run.log). 62 networks; open throughout: the driver's stream, the executor's, the agent's tunnel; 20 new calls a second from two callers.

| | New calls fail for | What is open |
|---|---|---|
| Stopped | as long as it is: nothing reaches anything, by name or address | ends |
| **Killed, and started again by Docker** | **about 8.7 s**, as Docker puts it on its 62 networks one by one | ends at once |
| **Handed over** to a second one, started beside it | **none failed**. The second takes 7 s to be ready | goes on until the deadline of the first (12 s here, set beforehand), then ends |
| **Two standing side by side, one killed** | **none failed** | ends where it went through that one; through the other it goes on |

A gateway takes 16 MiB, and being on two costs each container one connect more (0.12 s).

## Verdict

**`confirmed`**: fail closed, and a planned change without a failed call. An unplanned end of a single one is an outage of seconds.

## Limits

- **8.7 s is on the edge of SVC-34**, by which a service closes a run 8 to 10 s after its last connection ended: a crash of a single gateway could end every open run. Not run with our services; from the requirement.
- **One or two is an open decision of the user's**, [3 in the list](../agentgateway/README.md#decisions).
- The second address of a name is used only by programs that try it: Python, `curl` and `nc` do.
- No gateway hands an open connection on. Streams of hours end at some point; ours connect again every second already.
- That `docker compose up` makes a gateway anew, and who then connects it to the runs' networks, was not tried.

## Implications

Whoever makes a gateway's container anew must put it on every open run's network, as the sandbox service does for the services today (NET-06). It can: it has the Docker broker's socket and needs no gateway for that.
