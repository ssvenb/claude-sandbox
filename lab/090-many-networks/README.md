---
tests: []
verdict: confirmed
---

# 090: a network for each container, coming and going

## Assumption

> One running agentgateway serves 60 networks at once, sessions start and end beside it without a restart and without ending anybody's connection, and a start takes no longer than today's 1.5 to 2 s for its networks.

Source: task of 2027-01-02, on the user's design decision of that day ("The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."), part D.

## Hypothesis

Docker and the gateway both take it. It fails if a limit is met below 60, an open connection ends, or a start takes longer.

## Criteria

- **Confirmed:** 20 sessions of three containers run, a stream and a tunnel stay open throughout, and networks, connects and the rule take under 2 s.
- **Refuted:** one of these does not hold. By the task, `refuted` only after the user has answered.

The criteria are the task's. This page was written after the first runs, not before.

## Timebox

45 minutes. Used: under 30.

## Setup and versions

The [stand](../agentgateway/README.md#087-to-095): agentgateway v1.9.0, Docker 29.10.2, each container on a network of its own. 

## How to run

`./run.sh` (about 70 s).

## Results

Raw: [results/run.log](results/run.log).

| | Measured |
|---|---|
| One session of three, one after another | network 0.08 s, connect of the gateway 0.12 s, each three times; the rule 0.35 s: **about 0.9 s**, and as much at the 20th as at the 1st |
| With the three containers' own start (0.45 s each) | 2.1 s; side by side 0.8 to 1.2 s |
| 20 sessions | 62 networks; the gateway **16 MiB**; its file 53 KB, 61 routes; an op 0.33 ms |
| A stream and a tunnel all the while | never ended, no pause |
| Ten sessions ended, one started in their place | 0.7 s each to end; the same gateway process throughout |
| On to **150 networks** | nothing refused, a connect still 0.11 s |
| What restarts cost | see [091](../091-all-depends-on-it/README.md): Docker puts a **restarted** container on its networks one by one |

**Against today** (at most 7 networks and about 10 connects, 1.5 to 2 s, `spec/ARCHITECTURE.md`): a run of six containers needs 6 networks and 6 connects, and none of the `-out` networks, since the way out is the gateway's. By these figures 1.2 s and the rule's 0.35 s, **about 1.6 s one after another** (inference, not run with six).

**The generator** ([generate.py](generate.py)) is 20 lines: the rules of 087 and 089 once, and the containers as data.

## Verdict

**`confirmed`**: no limit met up to 150 networks.

## Limits

The sandbox's Docker, not a real host. Two containers of each session were idle. Above 150 was not tried. With internet egress in the same file it would be longer (see [092](../092-credential-routes/README.md)).

## Implications

The networks are no obstacle. That a session's containers have a network each also does away with the special cases of `R-own`, `R-agent`, `R-<n>` and `R-…-out`.
