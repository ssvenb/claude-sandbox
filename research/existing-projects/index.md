**Feasibility:** no assumptions

# Could an existing project replace what we wrote ourselves?

Analysis of 2026-12-29, with follow-ups of 2026-12-30 and 2027-01-01. [Plan](plan.md) · [OpenShell](findings/01-openshell.md) · [Our parts against it](findings/02-mapping.md) ·
[The others](findings/03-others.md) · [What adopting would mean](findings/04-adopting.md) · [The simpler target](findings/05-simpler-target.md) ·
[Options](options.md) · [Sources](sources.md)

**The whole market**, hosted products and prices included, is in a topic of its own: [alternatives](../alternatives/index.md) (2027-01-01). It proposes a PoC of Docker Sandboxes before the decision on OpenShell.

The four conflicts: [the broker](findings/06-broker.md) · [Docker beside the agent](findings/07-docker-sidecar.md) ·
[VPN at the proxy](findings/08-vpn-upstream.md) · [restarts](findings/09-restarts.md)

After the user's answers: [the answers and what they change](findings/10-users-answers.md) · [one shared container for trusted code](findings/11-shared-trusted.md) ·
[towards a PoC of OpenShell, and its results](findings/12-poc-openshell.md) · [the container layout, if it is adopted](findings/13-container-layout.md) ·
[plugins and agents then, a proposal](findings/14-plugin-agent-interfaces.md)

The user's design of 2027-01-01, if it is adopted: [a container for each part, all access by OpenShell](findings/15-levels.md) · [KVM, networks and connections of a sandbox](findings/16-sandbox-limits.md) ·
[Docker through the broker](findings/17-docker-broker.md) · [a VPN for each credential](findings/18-vpn-per-credential.md) · [the same with agentgateway in OpenShell's place](../alternatives/findings/10-agentgateway-policy-point.md)

## Answer

**Not yet, but possible.** The [PoC of OpenShell](findings/12-poc-openshell.md#results) refuted nothing. Docker, restarts and the VPN by policy work; open internet and Claude's subscription work as far as they could be tried.

- **Recommendation:** build first what both ways need, close [four small gaps](options.md#still-to-be-shown-smallest-step-first), then bring OpenShell in beside today's way for one project group, and only then decide.
- **It would not save much code:** by our estimate (inference, medium) under a tenth of ours, with work for each of its weekly releases. What it saves is keeping up the wall around the agent ourselves ([costs](options.md#what-a-costs)).
- **It cannot run in our own sandboxes** (Sysbox); work on it needs a virtual machine.

**The user's design of 2027-01-01** ([15](findings/15-levels.md)), **with all access through OpenShell, holds by the sources; nothing of it is tested.** Rules by path replace our secrets for shared brokers. **Two recommendations go against the user's own decisions and are for the user to settle:** the agent's VM in the agent's own sandbox without a KVM broker (against 1 and 4; its price is `/dev/kvm` open to all programs of the agent), and Docker in that VM instead of Sysbox (against 3 and 6).
Exceptions left: the forward proxy, and a router from the second VPN on. Each restart of the gateway ends the local VM.

**Without OpenShell: keep our architecture, move Docker, the VPN and the GitHub token out of the agent's container, and let trusted code share containers.**

- **OpenShell cannot give open internet by itself.** Its policies cannot allow every public host, and it runs out of names after about 500. Most other objections have
  fallen with the user's answers.
- **The guarded way out became smaller.** The agent keeps its open network. Our credential proxy, already shared by all runs, adds the GitHub token; what the agent holds is worthless elsewhere. No
  proxy for each run, no list of hosts.
- **Docker in a Sysbox container beside the agent: do it.** The agent needs no root then. One trap: its container must have `no-new-privileges`. Packages come from the image or on request.
- **The VPN outside the agent's container: do it**, for a declared list of hosts and ports.
- **Interrupted runs should go on by themselves.** Today a resumed run loses unpushed files, and nobody continues a turn that was cut off.
- **Then the trusted containers of a run can go**: one executor and one gcp-vm broker for all runs. Of the steps here it simplifies most (inference, not measured), and it is independent of OpenShell.
- **None of the other projects fits as a whole**, and **VS Code should have an address of its own**, as before.

The [recommendation](options.md) has the steps, the comparison and the trade-offs.

## Questions only you can answer

Six were answered on 2026-12-30 ([answers](findings/10-users-answers.md#the-answers)). Open:

| # | Question | What it decides |
|---|---|---|
| 1 | How long may the files of an interrupted or stopped run be kept? | Disk, and whether a run resumed days later still has its unpushed work. Not answered |
| 2 | Did "the session container may hold Docker's socket" mean our trusted sandbox service, not the agent's container? | We read it so. The agent's container with the socket would be root on the host |
| 3 | May agents reach your local network, as they can today? | Whether the open way out gets a rule against private addresses |
| 4 | Can you give a GitHub token of a user that can read one private repository, and a token of `claude setup-token`, for two more runs of the PoC? | ASM-79 and ASM-47, two of the four gaps |
| 5 | What should become less: the keeping up of the wall around the agent and its credentials (A takes that off us), or code of our own (A saves little; sharing trusted containers saves some, not measured)? | Which option serves your aim better |

The design of 2027-01-01 adds six of its own: [page 15](findings/15-levels.md#questions).

## What we could not find out

- Whether any of it works as documented: only OpenShell was tried. What a PoC would test, and [in which order](options.md#assumptions-for-a-poc), is ASM-45 to ASM-53 and ASM-66 to ASM-79 ASM-82 to ASM-84, ASM-99, ASM-104 and ASM-106 to ASM-112.
- When OpenShell will allow any public host (#3856) or fix a crashed gateway (#4910); neither has a date.
- Whether an ordinary container can join the network of a Sysbox one (ASM-66). If not, test containers are at `docker:<port>`, not at `localhost`.
- Whether Docker Sandboxes' licence allows use inside another product. Its agreement, read on 2027-01-01, [speaks of redistributing images alone](../alternatives/findings/03-foundations.md#docker-sandboxes).
