**Feasibility:** open

# What else is out there: managed products, self-hosted projects, foundations, parts

Survey of 2027-01-01, prices of that day. [Plan](plan.md) · [1 Managed](findings/01-managed.md) · [2 Self-hosted, orchestrators and UIs](findings/02-self-hosted.md) · [3 Foundations](findings/03-foundations.md) · [4 Parts](findings/04-parts.md) · [Costs](findings/05-costs.md) · [6 Claude Code's cloud](findings/06-claude-cloud.md) · [7 Roles there](findings/07-claude-cloud-roles.md) · [8 The user's answers](findings/08-users-answers.md) · [9 Scion](findings/09-scion.md) · [10 agentgateway as the policy point](findings/10-agentgateway-policy-point.md) · [11 Everything through it](findings/11-central-gateway-design.md) · [12 A mesh for Docker?](findings/12-mesh-for-docker.md) · [13 Zero trust for agents](findings/13-zero-trust-for-agents.md) · [14 All security at the gateway, tried](findings/14-central-gateway-poc.md) · [Sources](sources.md)

It goes on from [existing-projects](../existing-projects/index.md), which looked only at isolation, credentials and access control and left hosted services out. OpenShell is treated there; adopting it stays undecided. Nothing was run but agentgateway, in a [PoC of the same day](#agentgateway) and [one of the day after](#central-gateway-poc).

## Answer

**Nothing replaces the whole. Keep ours, and look at three things.** By the [user's answers](findings/08-users-answers.md) what counts is how finely rights, roles and orchestration can be set; a vendor holding the data, closed source, and doing without the VPNs or the other agents are all acceptable. **So keep the roles and the orchestrator, and change what lies below them first.** Over a hundred projects and products were found, about forty of them read closely.

| Tier | Could replace | Why |
|---|---|---|
| [1 Managed](findings/01-managed.md) | **The whole for some projects, not for all** | Claude Code's cloud has sessions that steer others, Docker, keys kept outside, at no extra price. But no rights by role, no cap, few events: [coarser than ours](findings/07-claude-cloud-roles.md#granularity) where the user minds. Claude alone and no VPN weigh less |
| [2 Self-hosted](findings/02-self-hosted.md) | **Nothing yet** | Google's Scion is near in shape, [but not in rights by role](findings/09-scion.md#granularity); no Docker inside, no VPN, Claude's login in the agent's container |
| [3 Foundations](findings/03-foundations.md) | **The wall, Docker and the adding of keys** | **Nearest to what the user wants**: Docker Sandboxes does all three on one's own machine, free, and leaves our roles and orchestrator whole |
| [4 Parts](findings/04-parts.md) | **The inside of our credential proxy; the AnyConnect client** | agentgateway; wazum/openconnect-proxy. Who may do what, and the minting of tokens, stays ours |

**What nobody else combines:** NetBird and AnyConnect for the agent, rights for each role, three agents on the user's own plans, Claude's login outside the container. Of these the user needs the rights for each role, and the orchestrator that goes with them; the rest is a wish. That is less than what the project keeps up today.

<a id="claude-codes-cloud"></a>
## Follow-up: Claude Code's cloud in depth

The user's four questions, [planned](plan.md#follow-up-claude-codes-cloud) and answered on 2027-01-01. Nothing was run, nothing is decided.

| Question | Answer |
|---|---|
| **What does it lack?** | [The table](findings/06-claude-cloud.md#gap). For the user one gap decides: **granularity**. Every session acts on GitHub **as you**, whatever its role, so a reviewer there cannot approve what a coder there opened; no cap, no events by role. No other agents and no VPN besides |
| **Is it extensible?** | [Yes, less so in projects](findings/06-claude-cloud.md#extension-points): a project's threads ignore a repository's MCP servers, hooks and permission rules, and take connectors, plugins, skills and an environment instead |
| **Our own MCP servers?** | [Yes](findings/06-claude-cloud.md#mcp), over public HTTPS. They can tell the environment that calls, not the session. It would be our first door from the internet. [A tunnel for AnyConnect](findings/06-claude-cloud.md#vpn-tunnel): single calls yes, ports no; not worth building by itself |
| **Roles and an orchestrator?** | [Smallest way](findings/07-claude-cloud-roles.md#recommended): a project for each role, each with an environment and key of its own, and one gateway of ours that holds the rights. Only if sessions have [no other way to the repository](findings/06-claude-cloud.md#keep-out). Within one project, rights by role cannot be enforced. [Nearest to ours](findings/07-claude-cloud-roles.md#granularity) on Ultra: scheduled tasks as roles under an orchestrator of ours, still coarser |
| **What would it cost the user?** | [Ultra is nearly used up](findings/05-costs.md#the-users-own-case). A plain project draws about the same; a project for each role may overrun it by some $450 a month, $1,930 at worst (rough estimate) |

**It stays behind the trial below**: first a plain project, then an hour or two of checks by hand (ASM-119, ASM-122, ASM-123), and only then anything built. Threads in our own containers (ASM-124) would need a proxy of ours to hold the Claude login, a [named risk](findings/06-claude-cloud.md#terms) under Anthropic's terms.

<a id="scion"></a>
## Follow-up: how Scion works

The user's question, [planned](plan.md#follow-up-scion) and answered on 2027-01-01 from its source of that day: [page 09](findings/09-scion.md).

**One server starts coding agents in containers, each in a terminal of its own, with a web UI over it; agents start and message each other by a command line.** In shape it is ours. It would not make ours simpler where the user minds:

- **Roles have no rights of their own at GitHub**: one App, one set of permissions for a project. So a reviewer there cannot approve, and a lead may start any role.
- **The wall is weaker**: Claude's login inside, and with Docker and a local server the agents are on the host's network.
- Taking it whole would spare us the web UI, sessions and containers, and have us write roles, tokens, events and merging again on top of a program that changes daily.

**Recommendation: leave it.** The steps below stay as they are. Its authors' notes on [Docker Sandboxes](findings/09-scion.md#sbx) should be read before the PoC of step 2.

**MicroVMs by a runtime of our own choice**, and OpenShell's MicroVM driver, against Docker Sandboxes: a topic of its own, [microvm](../microvm/index.md). It puts Kata before smolvm (ASM-116) as the substitute, should Docker Sandboxes fail.

<a id="agentgateway"></a>
## Follow-up: agentgateway as the one policy point

The user's question, answered on 2027-01-01 from a PoC (lab/077 to 086): [page 10](findings/10-agentgateway-policy-point.md).

**Could all access go through it in the design with containers on three levels? Yes for what was tried**: eight experiments `confirmed` within their limits, two `inconclusive` for want of a real Claude login (ASM-117 is one). It needs a Docker network for each session, or else a secret of ours for each, both against a part of the user's decision 7, and five settings that are not its defaults. To be shown first: the real Claude login (ASM-129). A real host (ASM-130) has been since, `doable`. Minting tokens, writing the rules, `maxSessions` and ownership stay ours.
Nothing is decided; [two points](findings/10-agentgateway-policy-point.md#open) are open for the user.

<a id="central-gateway"></a>
## Follow-up: everything through agentgateway, on the trusted side too

The user decided on 2027-01-02 to try it, and asked: "Is this a common pattern? What problems might arise with it?" [Planned](plan.md#follow-up-central-gateway), answered from standards, documentation and source, nothing run: [page 11](findings/11-central-gateway-design.md).

- **Common?** Its parts are (one enforcement point, micro-segmentation, an egress gateway with the keys). One shared proxy for all internal traffic, the address as the only identity and services without checks are not. Each has its critics, [not all of whom apply here](findings/11-central-gateway-design.md#against); on services without checks OWASP is against and NIST allows it where nothing can go round the gateway.
- **A light mesh for Docker stacks instead?** None found that is light and common. Common there are several networks and a reverse proxy, which the design takes to its end. No mesh recommended: [page 12](findings/12-mesh-for-docker.md).
- **Problems?** One wrong rule opens everything, and its rules fail open without a word; the gateway is the prize and the bottleneck, and an outage of over 8 s would close every open run (a crash took 8.7 s in the PoC); security fixes come with a new minor version about once a month.
- **Sound here, under [five conditions](findings/11-central-gateway-design.md#recommendation)**: two instances, the services keep their lists of callers, generated and probed rules, no long-lived secret in the gateway, runs that outlast its absence. The handshake goes last.

Adopting it is not decided. Assumptions ASM-131 to ASM-136, all `untested`; [six decisions](findings/11-central-gateway-design.md#decisions) are the user's.

<a id="zero-trust-agents"></a>
## Follow-up: what else enforces zero trust for agents?

The user's question of 2027-01-02, [planned](plan.md#follow-up-zero-trust-agents) and answered from standards, drafts and product documentation, nothing run: [page 13](findings/13-zero-trust-for-agents.md).

- **Two families.** Products for untrusted agents shut the agent in and let a proxy outside decide and add the keys; the user's design is of this kind. Companies with many agents give each a cryptographic identity, which needs an identity provider or a cloud.
- **Nothing found replaces the design at a cost that fits one machine.** E2B has the same form, one proxy for many sandboxes known by address; OpenShell on Docker and GitHub give each sandbox a proxy of its own.
- **Recommended:** stay, with two gateways as page 11 says; one for each session is the stronger form and gives up "one central component" (ASM-137, `untested`). The container alone as the caller, no token. A unix socket for the host. The services keep their lists of callers and, for now, the handshake; [where this goes against the user's decisions](findings/13-zero-trust-for-agents.md#departures).

[Five decisions](findings/13-zero-trust-for-agents.md#decisions) are the user's; they sharpen page 11's and the design's open ones.

<a id="central-gateway-poc"></a>
## Follow-up: the second PoC, all security at the gateway

Can agentgateway carry all security mechanisms, so that the containers hold application code alone? [Planned](plan.md#follow-up-central-gateway-poc) and answered on 2027-01-02 from lab/087 to 095: [page 14](findings/14-central-gateway-poc.md).

- **Yes for who may call what, what leaves a session, and the keys on the way out**, with stand-ins for the services: all nine experiments `confirmed` within their limits, ASM-130 among them (a virtual machine, not bare metal). Not carried: Google's `accessBoundary`.
- **Ours stay** what depends on state, making tokens, and the containers with their networks. To be written above all: the HTTP form of the ops, and a writer of token files.
- **The whole rests on ASM-131**, whether a container can take another's address, still `untested`. Recommended to be run before the user decides.

Nothing is decided. [One table](findings/14-central-gateway-poc.md#decisions) has every open decision with the PoC's, page 11's and page 13's recommendation.

## Across the tiers

● yes, ◐ in part, ○ no or not found. The seven points are the [plan's](plan.md#what-a-candidate-is-held-against); months from [Costs](findings/05-costs.md#comparison), estimates, light / heavy, with one's own plan and, where one is needed, the user's rented machine. The user's case is heavy.

| | 1 Agents, plans | 2 Roles, steering | 3 Web UI | 4 Keys outside | 5 VPN | 6 Docker, internet | 7 Own machine | $ a month |
|---|---|---|---|---|---|---|---|---|
| **claude-sandbox** | ● | ● | ● | ◐ GitHub's short token is inside | ● | ● | ● | 132 / 232 |
| Claude Code, cloud | ◐ Claude | ◐ no rights | ◐ | ● | ○ | ● | ○ | 100 / 200 |
| Copilot, cloud | ◐ its own credits | ◐ no reviewer | ◐ | ◐ | ◐ Tailscale | ◐ | ◐ | 741 / 8,509 by credits |
| Codex Cloud | ◐ OpenAI | ◐ | ● | ● | ◐ Tailscale | ◐ | ○ | 100 / 200 to 500 |
| Amp, own machine | ◐ | ◐ | ● | ◐ | ◐ | ◐ | ◐ loop at Amp | 152 / 252 |
| Paradev, its cloud | ● | ◐ | ◐ an app | ● | ○ | ● | ○ | 165 / 1,658 |
| Tembo | ◐ | ◐ | ● | ◐ | ◐ **AnyConnect** | ● | ○ | 160 / 567 |
| Scion | ◐ | ◐ no rights | ◐ | ◐ | ○ | ◐ | ● | 132 / 232 |
| OpenHands Canvas | ◐ | ◐ | ● | ○ | ○ | ◐ | ● | 132 / 232 |
| Docker Sandboxes, local | ● ASM-113 | ○ ours | ○ ours | ● | ○ ASM-115 | ● | ● | 132 / 232 |
| smolvm | ◐ ASM-116 | ○ ours | ○ ours | ● | ○ | ● | ● | 132 / 232 |

## Recommendation

The first two can go side by side; the second is the one that keeps what the user minds.

1. **The user tries Claude Code's cloud with Projects for one project** (ASM-118). It costs nothing with a plan they have, and no code. It answers more than any PoC: whether the finer rights, roles and orchestration of ours are missed.
   *Trade-off:* `gh pr` refused there; it draws on a weekly limit that is nearly used. The reviewing thread can comment but not approve, since both threads are the user ([why](findings/06-claude-cloud.md#github)).
2. **A PoC of Docker Sandboxes (local), before more is built on OpenShell** (ASM-113, ASM-114; ASM-115 on the VPN only as a wish now). Read [six notes from Scion's authors](findings/09-scion.md#sbx) first. It keeps our roles, tokens and orchestrator, and has what OpenShell lacks or left open: Docker inside, open internet, Claude's login outside (by our reading of its documentation), a command of ours for each token.
   *Trade-off:* no rules by path, a daemon and **`/dev/kvm` on the host**: whether the rented machine has it comes first. Closed source and the sign-in are fine with the user; that it may not be shipped as ours counts the day it is given to others. Should it fail, **smolvm** (ASM-116): young, nearly one person's, and with 113 published advisories, 6 critical and 44 high, holes in the very wall it would be. All the critical ones are fixed, but it is a substitute to be doubted, not a safe second choice.
3. **agentgateway inside our credential proxy**, only if [option B](../existing-projects/options.md) is built (ASM-117, now `inconclusive`: all held but a prompt answered by Claude's real API, not tried). It would spare us writing how TLS is opened for chosen hosts. In the levels design it could be more: [the policy point](findings/10-agentgateway-policy-point.md).
   *Trade-off:* a large program for a small task, and sign-ins, minting and runs stay ours.

**Leave it, no PoC:** Scion, until [three things](findings/09-scion.md#again) have come. **Use when its step comes:** wazum/openconnect-proxy. **Not worth more time now:** hosted foundations, other UIs, other minters.

**This does not change [existing-projects' recommendation](../existing-projects/options.md)**: the steps both ways need stay first. It adds a rival to OpenShell before the decision.

<a id="questions-only-the-user-can-answer"></a>
## Questions only the user can answer

Questions 1 to 6 are [answered](findings/08-users-answers.md) (2027-01-01). Open, besides [two on agentgateway](findings/10-agentgateway-policy-point.md#open) [six on the design around it](findings/11-central-gateway-design.md#decisions) and [five on its mechanism](findings/13-zero-trust-for-agents.md#decisions), all gathered with the PoC's own [in one table](findings/14-central-gateway-poc.md#decisions):

| # | Question | What it decides |
|---|---|---|
| 7 | May a part of ours be reached from the internet? Today none can (SEC-96) | Every way to enforced roles in Claude Code's cloud, and the tunnel for AnyConnect |
| 8 | Is the aim less code of ours, or no sandboxes on a machine of ours? | [What lies below ours, or a way in the cloud](findings/07-claude-cloud-roles.md#recommendation) |
| 9 | Does the rented machine have `/dev/kvm`? (`ls /dev/kvm` says so) | Whether Docker Sandboxes, smolvm or OpenShell's VMs can run there at all |

**A named risk, not a question:** our credential proxy keeps and renews Claude's login, which [Anthropic's terms](findings/01-managed.md#terms) bar developers from. The user does not ask Anthropic.

## What we could not find out

- Whether any of it works as documented: only [agentgateway](findings/10-agentgateway-policy-point.md) was run.
- The [prices and quotas](findings/05-costs.md#no-price-to-be-had) that vendors do not publish.
- Claims that rest on [secondary sources](sources.md#weak), named there.
- The field moves weekly: prices and names are good for a few weeks at most.
