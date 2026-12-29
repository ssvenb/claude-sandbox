**Feasibility:** no assumptions

# Could an existing project replace what we wrote ourselves?

Analysis of 2026-12-29. [Plan](plan.md) · [OpenShell](findings/01-openshell.md) · [Our parts against it](findings/02-mapping.md) ·
[The others](findings/03-others.md) · [What adopting would mean](findings/04-adopting.md) · [The simpler target](findings/05-simpler-target.md) ·
[Options](options.md) · [Sources](sources.md)

## Answer

**No. Keep our architecture, and borrow one idea: a guarded way out for the agent.**

- **The hypothesis is half right.** Keys outside the agent, added by a proxy with rules by method and path: that is solved elsewhere, and OpenShell does it well. The rest
  of what we have, trusted code for each run, conversations, roles, orchestration and the UI, no project we found covers together.
- **OpenShell fits neither today's architecture nor the simpler target.** Of 19 parts it covers 2, 7 partly, 6 not at all, and 4 conflict: its gateway holds Docker's socket and
  the keys together, its sandbox allows no root or Docker inside and no VPN, and restarting its gateway stops every agent.
- **None of the others fits as a whole** either. They need Kubernetes, are closed source, or are tools for one terminal.
- **What they do better than we do:** today our agent has open internet and holds its GitHub token. A proxy for each run can close both. `iron-proxy`, a small
  Apache-2.0 program, looks like it can do that without touching the rest.
- **The simpler target saves less than it seems.** Only gcp-vm has a process of its own to merge. The objection to putting the demo and VS Code together is right by the code,
  and points at a gap that exists already: VS Code should have an address of its own.

The [recommendation](options.md#recommendation-b-with-one-step-of-c) has the steps and trade-offs.

## Questions only you can answer

| # | Question | What it decides |
|---|---|---|
| 1 | Do your projects need open internet for the agent (web search, reading documentation), or would a list of hosts do? | Whether step 2 of the recommendation is worth it, or only the log and the hidden token |
| 2 | Which projects use `sudo`, Docker in the sandbox or a VPN? | If none does, two of the four conflicts with OpenShell fall away |
| 3 | May a run's traffic be decrypted by a program of the sandbox's? | Rules by method and path, and the hidden GitHub token, need it |

## What we could not find out

- Whether any of it works as documented: nothing was run. Assumptions ASM-45 to ASM-53 are what a PoC would test, in [the order given](options.md#assumptions-for-a-poc).
- Whether Docker Sandboxes' licence allows use inside another product; its text was not examined.
- When OpenShell will support federated Google credentials: the request has no date.
- Why its Docker driver stops sandboxes with the gateway, and whether that is to change.
