**Feasibility:** open

# Tier 1: fully managed products

Read 2027-01-01. Links are the sources; the full list is in [sources.md](../sources.md). Prices here are the plans'; a month under our profile is on [page 05](05-costs.md). "Not found" means not on the pages read. The seven points are those of the [plan](../plan.md#what-a-candidate-is-held-against).

**Could one replace the whole? No.** None covers private networks as we have them, rights for each role, and our three agents together. **Nearest without a new bill: Claude Code's own cloud sessions with Projects**. For the user what counts against it is its [coarser rights, roles and orchestration](07-claude-cloud-roles.md#granularity), not Claude alone nor the missing VPN ([answers](08-users-answers.md)).
**Nearest with a choice of agent: Paradev, Amp and Tembo.**

## Of the model and platform vendors

| | Agents · who pays the tokens | Sessions, roles | Web UI, demo | Keys outside the VM | Private network | Docker · internet | Runs on our machine | Plans a month |
|---|---|---|---|---|---|---|---|---|
| **[Claude Code, cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web.md)** with [Projects](https://code.claude.com/docs/en/claude-projects.md) (beta) | Claude · the subscription | Yes: one conversation starts and follows threads; model and effort set. Rights for each role: no | Chats, changes, pull requests. Demo port, VS Code: not found | **Yes**, GitHub's and ["network secrets"](https://code.claude.com/docs/en/cloud-environments.md) | **No** | **Yes** · open or a list | No | [Pro $20, Max $100, Ultra $200](https://claude.com/pricing); VM: "no separate charge" |
| [Claude Code, self-hosted environments](https://code.claude.com/docs/en/self-hosted-environments.md) (beta) | the same | the same | the same | Ours to do | Yes, our network | Ours | **Sessions yes**; transcripts at Anthropic | Team or Enterprise only: [$25 or $125 a seat, from 2 seats](https://claude.com/pricing) |
| [Claude Managed Agents](https://platform.claude.com/docs/en/managed-agents/overview.md) (beta) | Claude · API | By API | None | Yes, [placeholders](https://platform.claude.com/docs/en/managed-agents/vaults.md) | By a self-hosted sandbox | Docker ["limited availability"](https://platform.claude.com/docs/en/managed-agents/cloud-sandboxes-reference.md) | Sandbox only | [$0.08 a session-hour](https://platform.claude.com/docs/en/about-claude/pricing.md) and tokens |
| [Codex Cloud](https://learn.chatgpt.com/docs/environments/cloud-environments.md) | OpenAI · ChatGPT plan, no API key | Parallel tasks, subagents | Yes, private preview, SSH | **Yes**; OIDC for Google and AWS | **Tailscale only** | Docker daemon: not stated · open or a list | No | [Plus $20, Pro $100, $200, $500](https://learn.chatgpt.com/docs/pricing.md) |
| [OpenAI Agents API](https://developers.openai.com/api/docs/guides/agents-api/overview.md) | OpenAI · API | Subagents | None | Yes | By a self-hosted sandbox | Ours there | Sandbox only | [4 GB $0.12, 16 GB $0.48 for 20 minutes](https://developers.openai.com/api/docs/pricing.md) and tokens |
| [Antigravity Remote Agents](https://antigravity.google/docs/remote-agents/) (Google) | Google's harness, also Claude models · Google plan | Parallel, `/swarm` | Yes, live preview | Yes | Not found | Not found | By SSH to it | [$19.99, from $99.99](https://antigravity.google/pricing) |
| **[GitHub Copilot, cloud](https://docs.github.com/en/copilot/concepts/agents/cloud-agent/about-cloud-agent)** | **[Copilot, Claude, Codex](https://docs.github.com/en/copilot/concepts/agent-capabilities/about-agents/about-third-party-coding-agents)** (the last two preview) · Copilot credits | Parallel, custom agents. It [cannot approve or merge](https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/risks-and-mitigations), so our reviewer does not fit | Yes, ports | In part: secrets are environment variables | [Tailscale only](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/connect-to-a-private-network) | Not stated · firewall, can be off | **[Custom environment](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/create-a-custom-environment)** (preview), all plans; the wall stays ours | [Pro $10, Pro+ $39, Max $100](https://docs.github.com/en/copilot/get-started/plans), with $15, $70, $200 of credits; [sandbox by the second](https://docs.github.com/en/billing/concepts/product-billing/cloud-and-local-sandboxes) |
| [Kiro](https://kiro.dev/docs/cloud-sessions.md) (AWS) | Kiro, many models · credits | 10 at once | Yes | In part | Amazon VPC, Enterprise only | Not found | No | [$20, $40, $100, $200](https://kiro.dev/pricing/) |

**Gone or renamed:** Google's Jules [ended on 2026-12-31](https://jules.google/docs/changelog/). Microsoft's coding agent in the cloud is GitHub Copilot; its Foundry and Amazon's AgentCore are foundations ([page 03](03-foundations.md)).

**Claude Code's [Remote Control](https://code.claude.com/docs/en/remote-control.md)** belongs here too: Anthropic's web and phone UI steer a `claude` that runs on **our** machine, on every paid plan, not with an API key. It is a UI alone; wall, keys and VPN stay ours.

## Of other vendors

| | Agents · own subscription | Sessions, roles | Keys outside the VM | Private network | Docker | Runs on our machine | Plans a month |
|---|---|---|---|---|---|---|---|
| **[Paradev](https://docs.paradev.com/cloud-workspaces.md)**, formerly Superset; **MIT** | Any CLI agent, Claude Code and [Copilot](https://docs.paradev.com/supported-agents.md) among them · yes | [One agent steers others](https://docs.paradev.com/orchestration.md); roles with rights: not found | **Yes in its cloud**: "No API key or token is copied into the sandbox" | None in the cloud | Yes (inferred from its disk's contents) | [Yes, paid plan](https://docs.paradev.com/bring-your-own-cloud.md); then no wall between sessions, logins on that server | [$20, $60, $200](https://paradev.com/pricing). Desktop app; a full web UI not found |
| **[Amp](https://ampcode.com/docs/markdown/orbs)** | Its own; [Claude Code](https://ampcode.com/docs/markdown/model-selector) with Amp's tools · Claude, ChatGPT, Copilot and more | [Yes, agents start and steer agents](https://ampcode.com/docs/markdown/orbs/agent-to-agent) | In part: model keys yes, [own secrets are variables](https://ampcode.com/docs/markdown/orbs/handling-secrets) | Tailscale; our host's on own machines (inference) | [Yes](https://ampcode.com/docs/markdown/orbs/customizing) | **[Yes, free](https://ampcode.com/docs/markdown/orbs/self-hosted)**; the agent's loop and what it reads are at Amp | [$20, $50, $100, $200](https://ampcode.com/pricing) |
| **[Tembo](https://docs.tembo.io/features/sandbox/overview)** | Claude Code, Codex, Cursor, Amp · yes | Parallel, custom agents; steering by its API (inference) | In part; for GitHub and Claude not found | **[AnyConnect](https://docs.tembo.io/integrations/openconnect)** (preview, no interactive second factor) and Tailscale | Yes | Enterprise | [$60, $200](https://www.tembo.io/pricing), with $90, $400 of use |
| [Capy](https://capy.ai/llms.txt) | Its own · ChatGPT, Copilot; Claude: [an article says so](https://capy.ai/resources/use-claude-subscription-for-cloud-coding-agents), [the price page does not](https://capy.ai/pricing) | Yes, "Captains" | **[Yes, GitHub's too](https://capy.ai/security)** | Tailscale | Not found | [One Linux server with Docker](https://capy.ai/blog/capy-docks); loop at Capy | [$20, $100, $200](https://capy.ai/pricing) |
| [Devin](https://docs.devin.ai/work-with-devin/advanced-capabilities.md) (and Windsurf, now Devin Desktop) | Its own · ChatGPT plan, no Claude | Yes, strong | In part, OIDC | [OpenVPN, WireGuard](https://docs.devin.ai/onboard-devin/vpn.md) | Yes | [Outposts](https://docs.devin.ai/cloud/outposts/overview.md), loop at Devin | [$20, $200; Teams $80](https://devin.ai/pricing). [Trains on your data by default](https://docs.devin.ai/admin/security.md) |
| [Grok Build](https://docs.grok.com/build/agents-window/cloud-agent.md), formerly Cursor | Its own · no | Yes | [Yes, if set up](https://docs.grok.com/build/agents-window/cloud-agent/security.md) | [Tailscale, limited](https://docs.grok.com/build/agents-window/cloud-agent/vpn.md) | ["Edge cases"](https://docs.grok.com/build/agents-window/cloud-agent/setup.md) | [Yes](https://docs.grok.com/build/agents-window/cloud-agent/self-hosted.md), loop there | [$30, $100, $200](https://docs.grok.com/x-subscription/pricing.md) |
| [Conductor Cloud](https://www.conductor.build/docs/cloud/faq) (Meta) | Claude Code, Codex and more · yes | Yes | No | Not found | Not found | No | **No price on its pages.** Announced its end [in November](https://www.conductor.build/changelog/0.93.0-conductor-is-joining-meta), [took it back nine days later](https://www.conductor.build/changelog/0.94.2-conductor-is-back) |
| [Cloudroom](https://www.cloudroom.dev/docs/cloud-threads.md), Apache-2.0 | The most, DeepSeek Harness too · yes | Yes | **No**: an agent can read the logins | Not found | Not found | [Yes](https://www.cloudroom.dev/docs/faq.md) | [$50, $150, $500](https://www.cloudroom.dev/pricing). 3.5 months old |
| [Factory](https://factory.com/pricing) | Its own · ChatGPT, Copilot; Claude "not eligible" ([docs](https://docs.factory.com/llms-full.txt)) | Yes | Not read | Not found | Not stated | By remote control | $20, $100, $200 |

**Read less closely, prices only:** [Talyn](https://www.talyn.dev/pricing) $40, $100 (no private network at all, [by its own words](https://www.talyn.dev/docs/security)) · [Blocks](https://www.blocks.team/pricing) $60, $200 · [Replicas](https://replicas.dev/pricing) $50, from $200 · [boxes.dev](https://boxes.dev) $19, $99, $249 ·
[CloudCLI](https://cloudcli.ai/pricing) €7, €20 flat, the cheapest (self-hosted, [page 02](02-self-hosted.md)) · [EnvHaven](https://envhaven.com/pricing) $19.99 to $79.99, a server with agents · [Zuse](https://www.zuse.sh/pricing) $20 to $200 · [Superconductor](https://www.superconductor.com/pricing) $100 · [Niteshift](https://niteshift.dev/pricing) $50 ·
[Nori](https://noriagentic.com/#pricing) $99 · [Warp](https://www.warp.dev/pricing) $3.50 an agent hour, Claude Code there only by API key · [Augment Cosmos](https://www.augmentcode.com/pricing) $20, $100 and 40 % on tokens · [Kilo](https://kilo.ai/pricing) from $0.60 an hour, all chats in one container · [Mistral Vibe](https://mistral.ai/pricing) $14.99, $74.99, its own models ·
[JetBrains Air](https://www.jetbrains.com/air/), cloud only for some customers yet · [Replit](https://replit.com/pricing) and [Builder.io](https://www.builder.io/pricing), for building apps, a poor fit.

**Gone:** Charlie ([until 2026-10-05](https://charlielabs.ai/blog/)); Ona, once Gitpod, [now OpenAI's](https://ona.com/stories/ona-joins-openai); Terragon, now a local app.

## What holds for all

- **Code and conversations leave the machine**, also where the sandbox is ours: the agent's loop, and with it every file it reads, runs at the vendor. With Claude Code today they reach Anthropic alone (a fact of the model, not of our design).
- **Training:** Anthropic's consumer plans [only if switched on](https://code.claude.com/docs/en/data-usage.md); OpenAI's Free, Plus and Pro [unless opted out](https://help.openai.com/en/articles/5722486-how-your-data-is-used-to-improve-model-performance); GitHub's individual plans [may, can be disabled](https://docs.github.com/en/copilot/how-tos/manage-your-account/manage-policies); Amp, Capy, Conductor: no.
- **NetBird is named by none, AnyConnect by Tembo alone.**
- **Dependence is no theory.** In half a year Jules and Charlie ended, Ona stopped its cloud, Conductor nearly did, and Cursor, Kilo, Augment and Superset changed owner or name (facts from the pages above, some by secondary sources; see [sources](../sources.md#weak)).
- **Claude Code's cloud has gaps of its own** ([in depth](06-claude-cloud.md)): GitHub's GraphQL [is refused](https://code.claude.com/docs/en/cloud-environments.md), so `gh pr` fails; a repository's hooks and permission rules [do not reach a project's threads](https://code.claude.com/docs/en/claude-projects.md); limits are reached "sooner".

<a id="terms"></a>
## Whose subscription may be used where

**Facts**, [Anthropic's terms for Claude Code](https://code.claude.com/docs/en/legal-and-compliance.md):

- Hosting the unmodified Claude Code, signed in to by its user, is allowed.
- Developers may not "collect, store, or intermediate Claude.ai credentials or session tokens", nor route requests through a plan "on behalf of their users".
- Plan limits "assume ordinary, individual usage".

And [its help page](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan): third-party use "still draw[s] from your subscription limits", a change being paused.

**Inference** (medium, no legal advice): products that keep a Claude login (Amp, Tembo, Paradev's cloud, exe.dev) live by Anthropic's tolerance. **Our own credential proxy stores and renews such a login too.** One user on their own machine is not plainly meant, but not plainly exempt either, and less so if the sandbox is given to others.
OpenAI is clearer: it [offers plan use to open-source, locally hosted apps](https://developers.openai.com/siwc/token-sharing-open-source.md) (preview).

## Assumption

ASM-118, for the one candidate worth trying, the user's own subscription in Claude Code's cloud.

**Confidence:** high on plans, prices and what a page denies; medium on "not found"; medium on how well one session steers others, which was read, not tried.
