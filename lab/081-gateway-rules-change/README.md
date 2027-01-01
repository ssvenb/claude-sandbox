---
tests: []
verdict: confirmed
---

# 081: rules that change while sessions run

## Assumption

> A session's rules are added, changed and taken away by the file without a restart of agentgateway and without ending the other sessions' open connections.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement).

## Hypothesis

The gateway watches its file. It fails if another session's download, tunnel or WebSocket ends, or a restart is needed.

## Criteria

- **Confirmed:** all of a's connections run to their end through every change, and each change counts within 10 s.
- **Refuted:** one of a's ends by it, or a restart is needed. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. Each session holds a download, a raw tunnel and a WebSocket open for 8 s.

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log).

| Change | Counts after | a's connections | b's open connections |
|---|---|---|---|
| Rule added, changed, taken away | about 0.3 s (up to 0.6 s in an earlier run, with nine others beside it) | go on | **go on to their own end, all three** |
| b's port taken away, deadline 2 s | 0.3 s | go on | the download ends; **tunnel and WebSocket go on** |
| Rule taken away, then `ss -K dst <b>` beside the gateway | 0.5 s more | go on | **all three end at once** |
| b's network taken away by Docker and given back | 0.1 s | go on | go on after the gap |

On a kept-alive connection the next request is refused. A broken file is reported and the old rules stay.

## Verdict

**`confirmed`** as worded.

## Limits

**A rule taken away does not end what is open**: a `ssh` session or a WebSocket lives on until one side ends it. agentgateway has no setting for it that we found. `ss -K` needs `NET_ADMIN` in the gateway's network namespace, and ends all of that session's connections, not one rule's. How long a change takes with many sessions was not measured.

## Implications

**Asked on 2027-01-01, the answer was "Accept it"**: a rule taken away counts for new connections alone, nothing of ours is written for it, and `ss -K` stays the known way should that change. ASM-111's "once it is taken away the connection ends" does not hold by agentgateway alone; with the one command beside it, it does.
