**Feasibility:** open

# What else is out there: managed products, self-hosted projects, foundations, parts

Survey of 2027-01-01, prices of that day. [Plan](plan.md) · [1 Managed](findings/01-managed.md) · [2 Self-hosted, orchestrators and UIs](findings/02-self-hosted.md) · [3 Foundations](findings/03-foundations.md) · [4 Parts](findings/04-parts.md) · [Costs](findings/05-costs.md) · [6 Claude Code's cloud](findings/06-claude-cloud.md) · [7 Roles there](findings/07-claude-cloud-roles.md) · [Sources](sources.md)

It goes on from [existing-projects](../existing-projects/index.md), which looked only at isolation, credentials and access control and left hosted services out. OpenShell is treated there; adopting it stays undecided. Nothing was run.

## Answer

**Nothing replaces the whole. Keep ours, and look at three things**, cheapest first. Over a hundred projects and products were found, about forty of them read closely.

| Tier | Could replace | Why |
|---|---|---|
| [1 Managed](findings/01-managed.md) | **The whole for some projects, not for all** | Claude Code's cloud has sessions that steer others, Docker, keys kept outside, at no extra price. But Claude alone, no VPN, no rights by role; code and chats lie at the vendor |
| [2 Self-hosted](findings/02-self-hosted.md) | **Nothing yet** | Google's Scion is near, without Docker inside or a VPN, and it puts Claude's login in the agent's container |
| [3 Foundations](findings/03-foundations.md) | **The wall, Docker and the adding of keys** | Docker Sandboxes does all three on one's own machine, free, closed source. smolvm is the open one |
| [4 Parts](findings/04-parts.md) | **The inside of our credential proxy; the AnyConnect client** | agentgateway; wazum/openconnect-proxy. Who may do what, and the minting of tokens, stays ours |

**What nobody else combines:** NetBird and AnyConnect for the agent, rights for each role, three agents on the user's own plans, Claude's login outside the container. Whether that is worth keeping up a project of this size is the real question, and [the user's](#questions-only-the-user-can-answer).

<a id="claude-codes-cloud"></a>
## Follow-up: Claude Code's cloud in depth

The user's four questions, [planned](plan.md#follow-up-claude-codes-cloud) and answered on 2027-01-01. Nothing was run, nothing is decided.

| Question | Answer |
|---|---|
| **What does it lack?** | [The table](findings/06-claude-cloud.md#gap). Three gaps decide: every session acts on GitHub **as you**, whatever its role; no other agents; no VPN. So a reviewer there cannot approve what a coder there opened |
| **Is it extensible?** | [Yes, less so in projects](findings/06-claude-cloud.md#extension-points): a project's threads ignore a repository's MCP servers, hooks and permission rules, and take connectors, plugins, skills and an environment instead |
| **Our own MCP servers?** | [Yes](findings/06-claude-cloud.md#mcp), over public HTTPS. They can tell the environment that calls, not the session. Single calls into a VPN, no ports. It would be our first door from the internet |
| **Roles and an orchestrator?** | [Smallest way](findings/07-claude-cloud-roles.md#recommended): a project for each role, each with an environment and key of its own, and one gateway of ours that holds the rights. Within one project, rights by role cannot be enforced |

**It stays behind the trial below**: first a plain project, then an hour or two of checks by hand (ASM-119, ASM-120, ASM-122), and only then anything built. If VPN and Docker at home must stay, a project's threads in our own containers are the nearer way (ASM-124).

## Across the tiers

● yes, ◐ in part, ○ no or not found. The seven points are the [plan's](plan.md#what-a-candidate-is-held-against); months from [Costs](findings/05-costs.md#comparison), estimates, light / heavy, with one's own plan.

| | 1 Agents, plans | 2 Roles, steering | 3 Web UI | 4 Keys outside | 5 VPN | 6 Docker, internet | 7 Own machine | $ a month |
|---|---|---|---|---|---|---|---|---|
| **claude-sandbox** | ● | ● | ● | ◐ GitHub's short token is inside | ● | ● | ● | 100 / 200 |
| Claude Code, cloud | ◐ Claude | ◐ no rights | ◐ | ● | ○ | ● | ○ | 100 / 200 |
| Copilot, cloud | ◐ its own credits | ◐ no reviewer | ◐ | ◐ | ◐ Tailscale | ◐ | ◐ | 741 / 8,509 by credits |
| Codex Cloud | ◐ OpenAI | ◐ | ● | ● | ◐ Tailscale | ◐ | ○ | 100 / 200 to 500 |
| Amp, own machine | ◐ | ◐ | ● | ◐ | ◐ | ◐ | ◐ loop at Amp | 120 / 220 |
| Paradev, its cloud | ● | ◐ | ◐ an app | ● | ○ | ● | ○ | 165 / 1,658 |
| Tembo | ◐ | ◐ | ● | ◐ | ◐ **AnyConnect** | ● | ○ | 160 / 567 |
| Scion | ◐ | ● | ◐ | ◐ | ○ | ◐ | ● | 100 / 200 |
| OpenHands Canvas | ◐ | ◐ | ● | ○ | ○ | ◐ | ● | 100 / 200 |
| Docker Sandboxes, local | ● ASM-113 | ○ ours | ○ ours | ● | ○ ASM-115 | ● | ● | 100 / 200 |
| smolvm | ◐ ASM-116 | ○ ours | ○ ours | ● | ○ | ● | ● | 100 / 200 |

## Recommendation, in this order

1. **The user tries Claude Code's cloud with Projects for one project** that needs neither VPN nor another agent (ASM-118). It costs nothing with a plan they have, and no code. It answers more than any PoC: whether what ours has beyond it is missed.
   *Trade-off:* code and chats at Anthropic, `gh pr` refused there, limits reached sooner. The reviewing thread can comment but not approve, since both threads are the user ([why](findings/06-claude-cloud.md#github)).
2. **A PoC of Docker Sandboxes (local), before more is built on OpenShell** (ASM-113 to 115). It has what OpenShell lacks or left open: Docker inside, open internet, Claude's login outside (by our reading of its documentation), a command of ours for each token.
   *Trade-off:* closed source, a Docker sign-in, no rules by path, a daemon and `/dev/kvm` on the host, no right to ship it as ours. If the closed licence rules it out, **smolvm** (ASM-116): young, nearly one person's, and with 113 published advisories, 6 critical and 44 high, holes in the very wall it would be. All the critical ones are fixed, but it is a substitute to be doubted, not a safe second choice.
3. **agentgateway inside our credential proxy**, only if [option B](../existing-projects/options.md) is built (ASM-117). It would spare us writing how TLS is opened for chosen hosts.
   *Trade-off:* a large program for a small task, and sign-ins, minting and runs stay ours.

**Watch, no PoC:** Scion, for Docker inside or rights by role. **Use when its step comes:** wazum/openconnect-proxy. **Not worth more time now:** hosted foundations, other UIs, other minters.

**This does not change [existing-projects' recommendation](../existing-projects/options.md)**: the steps both ways need stay first. It adds a rival to OpenShell before the decision.

<a id="questions-only-the-user-can-answer"></a>
## Questions only the user can answer

| # | Question | What it decides |
|---|---|---|
| 1 | May code and conversations lie at a vendor, for some projects or for none? | Whether tier 1 is open at all, and the trial |
| 2 | Is closed source acceptable for the wall around the agent, with a sign-in at Docker? | Docker Sandboxes, or smolvm in its place |
| 3 | Which projects really need NetBird or AnyConnect, and which Copilot or DeepSeek? | Without them most of what sets ours apart falls |
| 4 | Which plan do you have, and how much of its weekly limit does a busy week use? | The costs: the estimate's weakest number |
| 5 | Is the sandbox to be given to others? | Then a licence that bars shipping counts, and so do [Anthropic's terms](findings/01-managed.md#terms) |
| 6 | Our credential proxy keeps and renews Claude's login. Anthropic's terms bar developers from "collect[ing], stor[ing], or intermediat[ing]" it. Do you want to ask Anthropic? | A risk of ours today, whatever is chosen. We cannot settle it |
| 7 | May a part of ours be reached from the internet? Today none can (SEC-96) | Every way to roles in Claude Code's cloud that needs a server of ours |
| 8 | Is the aim less code of ours, or no machine of ours? | [Threads in our containers, or a gateway](findings/07-claude-cloud-roles.md#recommendation) |

## What we could not find out

- Whether any of it works as documented. No candidate was run.
- The [prices and quotas](findings/05-costs.md#no-price-to-be-had) that vendors do not publish.
- Claims that rest on [secondary sources](sources.md#weak), named there.
- The field moves weekly: prices and names are good for a few weeks at most.
