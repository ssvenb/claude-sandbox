---
tests: []
verdict: confirmed
---

# 089: into a session, and within one

## Assumption

> A run's executor and broker reach the ports of their own run's containers through the gateway, by HTTP and `ssh`, and no other run's; a broker that lets a session choose its target cannot be used against another session; and within a session the containers reach each other only where a rule says so.

Source: task of 2027-01-02, on the user's design decision of that day ("The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."), part C.

## Hypothesis

One rule of two parts (which kind may open which port of which kind; always within one run) is enough. It fails if anything of run a's reaches anything of run b's.

## Criteria

- **Confirmed:** the whole matrix is as the rule says, `ssh` works, and the misled broker is refused at the gateway.
- **Refuted:** one connection between two runs comes about. By the task, `refuted` only after the user has answered.

The criteria are the task's. This page was written after the first runs, not before.

## Timebox

45 minutes. Used: under 30.

## Setup and versions

The [stand](../agentgateway/README.md#087-to-095): agentgateway v1.9.0, Docker 29.10.2, each container on a network of its own. 

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log); on a real host: [095's](../095-real-host/results/089-on-the-vm.log).

| Tried | Observed |
|---|---|
| Eight containers of two runs × eight ports, by `CONNECT` | as the rule says; nothing between the runs |
| The same without the gateway, by address, from all eight | nothing; each with a listener reaches its own ports (the control) |
| `ssh` to a's agent | a's broker and executor log in; b's get 403 |
| a's agent asks a's broker to connect to b's container, by name, address, capitals, directly | **refused at the gateway each time**; to its own container it works |
| **Control: a broker that is one for all runs** | reaches b's container when a asks. The gateway knows the broker, not who asked it |
| Control: targets looked up in a table in place of a line for each port | refused: the block of private ranges holds for every target that is worked out |

**Lines:** 44. A run adds one for each container and one for each port that it offers; the rules are written once.

## Verdict

**`confirmed`**: as long as a broker belongs to one run.

## Limits

The broker is a stand-in, `ssh` is real. UDP was not tried. A program must speak `CONNECT` (`ssh` by `ProxyCommand` and `nc`) or HTTP with the target's name.

## Implications

- **A broker for each run**, as today, and never one for all: else the gateway cannot help.
- The secret that a plugin's process asks for today (SEC-115) can go.
