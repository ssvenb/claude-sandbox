---
tests: []
verdict: confirmed
---

# 078: how the gateway knows who calls

## Assumption

> agentgateway tells two session containers apart, and the one cannot pass for the other, without a secret that we mint.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement).

## Hypothesis

The source address is enough where each session has a network of its own. It fails if b gets a's rights.

## Criteria

- **Confirmed:** with one way at least b is refused whatever it sends, and nothing was minted.
- **Refuted:** every way needs a secret of ours, or b passes for a. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. Five ways, each on a port of its own.

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log).

| Way | a | b | Can b pass for a? | Minted by us |
|---|---|---|---|---|
| **Address, a network for each session** | 200 | 403 | **No**: forged headers change nothing; as root with a's address no connection comes about | **nothing** |
| Address, one network for both | 200 | 403 | **Yes, as root with `NET_ADMIN`**: it takes the address, also while a runs. Without capabilities no | nothing |
| Login on `CONNECT` | 200 | 403 | only with a's login | password |
| Client certificate | 200 | 403 | only with a's key | certificate |
| Bearer token | 200 | 403 | only with a's token | token |
| Login on `CONNECT`, seen inside an opened tunnel | 200 | 403 | only with a's login | password |

## Verdict

**`confirmed`**: by address, with one Docker network for each session.

## Limits

agentgateway can also take identities of a SPIFFE service, which is a service more; not tried. Two containers of one session on one network count as one caller, unless each has a network.

## Implications

Nothing minted is needed, as the user's decision 7 asked of OpenShell. **But Docker networks then carry the identity**, which that same decision wanted to be rid of for access control. They are also what 079 rests on.
