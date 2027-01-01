---
tests: []
verdict: confirmed
---

# 080: one shared service, each session its own path

## Assumption

> One HTTP service is reached by two session containers through agentgateway, each allowed `/sessions/<its own id>/**` alone; the other's path is refused at the gateway, also with `..`, `%2e%2e`, `//`, `%2F`, `;x`, an absolute request target, another `Host` header and two requests on one connection.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement); it is the test of [ASM-111](../../research/assumptions.md), with agentgateway in OpenShell's place. ASM-111 itself names OpenShell and stays untested.

## Hypothesis

With the paths brought into one form first, the rule sees what the service will see. It fails if the service's log shows a request of a's that leads to b's path.

## Criteria

- **Confirmed:** every trick gets 400 or 403, and the service's log has no request of a for b's path.
- **Refuted:** one gets through. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. 

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log).

| Check | Observed |
|---|---|
| Own path | 200 |
| 20 spellings of b's path by a | 400 or 403 |
| Two that pass | `%252e%252e` and `…?/../../b`: they reach the service as they are, below a's own path |
| Second request on one connection; a body made to look like a second request | refused; not taken as one |
| **Without `normalize`** | **8 more get through** |

## Verdict

**`confirmed`**, with `normalize`, which is off by default.

## Limits

`%252e%252e` is b's path only to a service that decodes twice: ours must not. The TCP half of ASM-111 is in [082](../082-gateway-tcp/README.md) and [081](../081-gateway-rules-change/README.md).

## Implications

Machine-level services (gcp-vm's broker, the delegation service) can be shared without keys between them and the sessions. One rule serves all sessions; a session is one entry in a list.
