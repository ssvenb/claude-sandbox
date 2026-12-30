**Feasibility:** no assumptions

# Could an existing project replace what we wrote ourselves?

Analysis of 2026-12-29, with follow-ups of 2026-12-30. [Plan](plan.md) · [OpenShell](findings/01-openshell.md) · [Our parts against it](findings/02-mapping.md) ·
[The others](findings/03-others.md) · [What adopting would mean](findings/04-adopting.md) · [The simpler target](findings/05-simpler-target.md) ·
[Options](options.md) · [Sources](sources.md)

The four conflicts: [the broker](findings/06-broker.md) · [Docker beside the agent](findings/07-docker-sidecar.md) ·
[VPN at the proxy](findings/08-vpn-upstream.md) · [restarts](findings/09-restarts.md)

After the user's answers: [the answers and what they change](findings/10-users-answers.md) · [one shared container for trusted code](findings/11-shared-trusted.md) ·
[**towards a PoC of OpenShell**](findings/12-poc-openshell.md)

## Answer

**Open: the user has decided on a PoC of OpenShell** ([plan](findings/12-poc-openshell.md)). It aims at having less to maintain ourselves. If the PoC fails, the answer is the one below.

- **What the PoC decides:** open internet by a proxy of ours beside OpenShell's own rules (ASM-79), then Docker from a Sysbox container (ASM-73), then restarts (ASM-72).
- **The VPN probably needs no changed driver:** the idea to be tried is one upstream proxy that holds it, and each sandbox's policy to say whether it may use it (ASM-82).

**Without OpenShell: keep our architecture, move Docker, the VPN and the GitHub token out of the agent's container, and let trusted code share containers.**

- **OpenShell cannot give open internet by itself.** Its policies cannot allow every public host, and it runs out of names after about 500. Most other objections have
  fallen with the user's answers.
- **The guarded way out became smaller.** The agent keeps its open network. Our credential proxy, already shared by all runs, adds the GitHub token; what the agent holds is worthless elsewhere. No
  proxy for each run, no list of hosts.
- **Docker in a Sysbox container beside the agent: do it.** The agent needs no root then. One trap: its container must have `no-new-privileges`. Packages come from the image or on request.
- **The VPN outside the agent's container: do it**, for a declared list of hosts and ports.
- **Interrupted runs should go on by themselves.** Today a resumed run loses unpushed files, and nobody continues a turn that was cut off.
- **Then the trusted containers of a run can go**: one executor and one gcp-vm broker for all runs. This is the largest simplification, and independent of OpenShell.
- **None of the other projects fits as a whole**, and **VS Code should have an address of its own**, as before.

The [recommendation](options.md) has the steps, the comparison and the trade-offs.

## Questions only you can answer

Six were answered on 2026-12-30 ([answers](findings/10-users-answers.md#the-answers)). Open:

| # | Question | What it decides |
|---|---|---|
| 1 | How long may the files of an interrupted or stopped run be kept? | Disk, and whether a run resumed days later still has its unpushed work. Not answered |
| 2 | Did "the session container may hold Docker's socket" mean our trusted sandbox service, not the agent's container? | We read it so. The agent's container with the socket would be root on the host |
| 3 | May agents reach your local network, as they can today? | Whether the open way out gets a rule against private addresses |

## What we could not find out

- Whether any of it works as documented: nothing was run. What a PoC would test, and [in which order](options.md#assumptions-for-a-poc), is ASM-45 to ASM-53 and ASM-66 to ASM-79 and ASM-82.
- When OpenShell will allow any public host (#3856) or fix a crashed gateway (#4910); neither has a date.
- Whether an ordinary container can join the network of a Sysbox one (ASM-66). If not, test containers are at `docker:<port>`, not at `localhost`.
- Whether Docker Sandboxes' licence allows use inside another product; its text was not examined.
