---
tests: []
verdict: confirmed
---

# 093: from the host to a service without our key

## Assumption

> The user's `run.sh` on the host reaches a service through agentgateway without our key, in a way that another local user is refused.

Source: task of 2027-01-02, on the user's design decision of that day ("The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."), part G.

## Hypothesis

There is at least one such way. It fails if in every way another local user gets an answer, or the secret.

## Criteria

- **Confirmed:** at least one way serves the user and refuses the other.
- **Refuted:** none does. By the task, `refuted` only after the user has answered.

The criteria are the task's. This page was written after the first runs, not before.

## Timebox

45 minutes. Used: under 20.

## Setup and versions

The [stand](../agentgateway/README.md#087-to-095): agentgateway v1.9.0, Docker 29.10.2, each container on a network of its own. 

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log), where the other user is a container in the host's network with another uid; on a real host with a real second user: [095's](../095-real-host/results/093-on-the-vm.log).

| | Unix socket | Client certificate | Token over TLS | Token without TLS |
|---|---|---|---|---|
| The user | 200 | 200 | 200 | 200 |
| Another user, the same program | no access to the socket | no access to the key | no access to the token | no access to the token |
| … straight at the port | there is none | ended in the handshake | 401 | 401 |
| **Another user listens there while the gateway is away** | cannot | gets nothing | gets nothing | **gets the token** |
| Secret of ours | **none** | a CA, two certificates, their renewal | a token, a certificate | a token |
| More to run | **one relay container** (`socat`, one line, a network of its own) | nothing | nothing | nothing |
| In `run.sh` | 2 lines | 3 lines | 3 lines | 1 line |

- **The gateway cannot listen on a unix socket itself**: `bindAddress` takes an IP address alone. Only its admin ports can.
- systemd's own socket relay on the host would need a port that the host reaches, and so every local user: it has to be a container (inference).
- **Every local user reaches each port of the gateway at its address on its way out**, published or not. Here it got 403, since the rules name callers; [095](../095-real-host/README.md) closes it a step earlier.

## Verdict

**`confirmed`**: three ways hold. **Which to take is open**, and the verdict does not depend on it.

## Limits

The user put the question aside on 2027-01-02 and wants further research first. Root and the `docker` group can do everything in each way, as today.

## Implications

**Recommendation: the unix socket.** It is the only way with no secret at all, and the host becomes a caller like the others: a container with a network of its own. See [decision 1](../agentgateway/README.md#decisions).
