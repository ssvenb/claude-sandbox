**Feasibility:** no assumptions

# What a month costs

Prices read 2027-01-01 on the vendors' own pages, US dollars without tax unless said. **V** = the vendor's figure, **E** = our estimate. The [profile](../plan.md#the-usage-profile) is assumed: light, 160 session-hours a month, 2 sandboxes; heavy, 1,560, 6 sandboxes.

## The answer

- **Inference decides, not the platform.** By API a heavy month is thousands of dollars of tokens; with a subscription it is $200 or so, up to limits that no vendor publishes.
- **So what matters most about a product is whether the user's own subscription works there.** In Claude Code's and Codex's clouds it does, at no charge for the machine.
- **Little is cheaper than today.** Claude Code's cloud saves the rented machine, $32 a month, and only if nothing of ours runs beside it; most others add $20 to $1,500 a month. Two Standard seats of a Team would be less in a light month, with less use in them.

## Tokens for a session-hour

| | $ a session-hour | Light | Heavy | From |
|---|---|---|---|---|
| Low | 1.6 | 260 | 2,535 | **V:** "around $13 per developer per active day" ([Anthropic](https://code.claude.com/docs/en/costs.md)); **E:** over the light day's 8 session-hours |
| **Middle, used below** | **5** | **800** | **7,800** | **E:** an agent works a third of its session-hour and waits for CI, a review or a person in the rest |
| High | 16 | 2,576 | 25,116 | **E, measured:** the session that wrote this and its five helpers, at work without a pause: 1.27 hours, $20.5 at API prices |

Measured from the sessions' own records: of the tokens, 23.5 million were read from the cache, 2.1 million written to it, 0.23 million were output; Claude Opus 5.6. That was research, not coding, and six sessions, so the spread is large. **Sonnet 5.6 costs exactly half**, each of its prices being half.

| $ for a million tokens (V) | Input | Cache write, 5 min | Cache read | Output | |
|---|---|---|---|---|---|
| Claude Opus 5.6 | 4 | 5 | 0.20 | 20 | [Anthropic](https://platform.claude.com/docs/en/about-claude/pricing.md) |
| Claude Sonnet 5.6 | 2 | 2.50 | 0.10 | 10 | same |
| Claude Fable 5.2 | 8 | 10 | 0.20 | 40 | same |
| gpt-6.2-sol | 2 | 2.50 | 0.10 | 10 | [OpenAI](https://developers.openai.com/api/docs/pricing.md) |
| gpt-6.3-astra | 8 | 10 | 0.40 | 40 | same |
| deepseek-v4-pro, off-peak (peak twice that) | 0.66 | none named | 0.022 | 1.98 | [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing) |

**Subscriptions** (V): Claude [Pro $20, Max $100 (5 times Pro), Ultra $200 (10 times Pro a week, no 5-hour limit)](https://claude.com/pricing); beyond it "usage credits" at API prices. ChatGPT [Plus $20, Pro $100 to $500](https://learn.chatgpt.com/docs/pricing.md). **How many session-hours a plan carries is published by neither**, so below we take $100 for light and $200 for heavy,
and that is the weakest assumption here: **if the heavy month overruns Ultra, each further session-hour costs about $5, here as anywhere.** [The user's own case](#the-users-own-case) is near that line.

<a id="comparison"></a>
## All in one table

All E, added from V prices: the platform for the month, then the total **with one's own plan** ($100 light, $200 heavy) and **by API** at the middle rate.

| | Platform, light / heavy | Total with a plan | Total by API | Note |
|---|---|---|---|---|
| **claude-sandbox today**, on the user's rented machine | 32 / 32 | **132 / 232** | 832 / 7,832 | [€30 a month](#the-users-own-case), the user's word. The same is in every row below that runs on one's own machine. Not counted: keeping it up, which draws on the same plan (715 commits in the 8 days to 2027-01-01) |
| *Tier 1* | | | | |
| **Claude Code, cloud** | 0 / 0 | **100 / 200** | not offered | VM 4 vCPU, 16 GB. A gateway of ours beside it needs a small machine again |
| Claude Code, self-hosted environments | 32, the rest in the seats | 82 / 182 to 282 | not compared | 2 seats at least: two Standard; Premium with Standard, or two Premium. Own machine |
| Claude Managed Agents | 13 / 125 | not allowed | 813 / 7,925 | Max and Ultra [bring $100, $200 of API credit](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers.md) a month, usable here. [At most 8 GB and 10 GB of disk](https://platform.claude.com/docs/en/managed-agents/cloud-sandboxes-reference.md), less than heavy asks |
| Codex Cloud | 0 / 0 | 100 / 200 to 500 | not offered | |
| OpenAI Agents API, hosted | 230 / 2,246 | not allowed | 1,030 / 10,046 | If each 20 minutes are billed. It has [1, 4 or 16 GB](https://developers.openai.com/api/docs/guides/agents-api/environments/openai-hosted.md), so light takes 16 GB too; with 4 GB, less than the profile, 58 and 858 |
| Copilot, GitHub's sandbox | 41 / 809 | no other plan | 741 / 8,509 | Max: $100 with $200 of credits; before $12 to $18 of included compute |
| Copilot, own machine | 32 / 32 | no other plan | 732 / 7,732 | the same plan |
| Antigravity · Kiro | 0 / 0 | from 100 · 100 / 200 | not comparable | Quotas not in numbers; credits are no tokens |
| Amp, its machines | 20 / 200 | 120 / 400 | 800 / 7,800 | The plan's $20 or $200 of tokens taken off |
| Amp, own machine | 52 / 52 | 152 / 252 | 832 / 7,832 | One's own plan needs the $20 plan |
| Paradev, its cloud | 65 / 1,458 | 165 / 1,658 | 865 / 9,258 | By GB-hours |
| Paradev, own machine | 52 / 52 | 152 / 252 | 852 / 7,852 | |
| Capy | 20 / 324 | 120 / 524 | 800 / 7,924 | With a ChatGPT plan; Claude's is uncertain |
| Tembo | 60 / 367 | 160 / 567 | 799 / 8,167 | |
| Devin · Grok Build · Factory | in the plan | Devin takes ChatGPT's for the tokens | 200 and more, each | Quotas not published, beyond them API prices |
| *Tier 2* | | | | |
| Scion, OpenHands, Coder Community and the rest | 32 / 32 | 132 / 232 | 832 / 7,832 | As today. OpenHands Teams: + $500 |
| *Tier 3* | | | | |
| Docker Sandboxes, smolvm, microsandbox, local | 32 / 32 | 132 / 232 | 832 / 7,832 | SlicerVM: + $25. All need KVM on that machine |
| Docker Sandboxes, cloud | 45 / 874 | 145 / 1,074 | 845 / 8,674 | |
| exe.dev | 75 / 315 | 175 / 515 | 875 / 8,115 | Heavy: 64 GB shared by 6 sandboxes |
| *Tier 4* | | | | |
| agentgateway, the openconnect container | 32 / 32 | 132 / 232 | 832 / 7,832 | |

<a id="the-users-own-case"></a>
## The user's own case

**From the user** ([2027-01-01](08-users-answers.md)): Ultra, $200 a month, "most of the weekly limit" used; a rented machine at €30 a month, $32 at [that week's rate](https://api.frankfurter.app/latest?from=EUR&to=USD) of 1.0585. So the heavy column on a plan: **$232 a month today**. What share of the limit "most" is was not said.

**Does the same work overrun Ultra in Claude Code's cloud?**

- **Fact:** cloud sessions [count like all other use](https://code.claude.com/docs/en/claude-code-on-the-web.md), and nothing is charged for the machine. ["Sooner"](https://code.claude.com/docs/en/claude-projects.md#what-draws-on-your-plan) is said of a project against **one** session.
- **Inference:** the user's work already runs in several sessions with a lead. In a plain project the coordinator takes the lead's place, so about the same is used. Ways with a coordinator for **each role** (c′) use more.
- **Fact:** past the limit work [waits for the reset](https://code.claude.com/docs/en/claude-projects.md#usage-and-cost) and goes on by itself, or is paid from "usage credits" at API prices. Ultra's $200 of API credit [does not cover Claude Code](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers.md).

**E, rough.** Assumed: "most" is 80 to 95 %, and today's use is worth the heavy month's $7,800 at API prices. Then one percent of the limit is worth some $80 to $100 a month.

| | Use against today | Of the limit | Overrun a month |
|---|---|---|---|
| Plain project | the same, give or take a tenth | 72 to 105 % | none, at worst about **$370** |
| A project for each role (c′) | 10 to 30 % more | 88 to 124 % | none to about **$1,930**; in the middle (87.5 %, a fifth more) about **$450** |
| Scheduled tasks and our orchestrator (d) | as the plain project | 72 to 105 % | as above |

**So: a plain project probably fits, c′ probably does not**, or only by waiting. The way out costs nothing: [Sonnet 5.6 costs half](#tokens-for-a-session-hour) of Opus by API, and lesser effort for some roles; how the plan itself counts a model is not published. Fable may take [half of the weekly limit](https://claude.com/pricing) at most, and every example role names it.
**To be read off, not guessed:** the usage page before and after the trial's first task, against a like task here.

<a id="hosted-sandboxes"></a>
## Hosted sandboxes, without tokens

E, from V rates: `fee + session-hours × (vCPU × rate + GB × rate) + disks − included credit`; 2 vCPU, 8 GB, 2 disks of 20 GB, or 4 vCPU, 16 GB, 6 disks of 40 GB. Where only busy CPU is billed the last column takes 10 % of it, as an agent mostly waits.

| | Rates (V): vCPU-hour · GB-hour · fee | Light | Heavy | At 10 % CPU |
|---|---|---|---|---|
| [microsandbox, shared CPU](https://microsandbox.dev/pricing) | 0.007 · 0.000375 · $20 as credit | 20 | 64 | |
| [microsandbox, reserved CPU](https://microsandbox.dev/pricing) | 0.048 · 0.003 · $20 as credit | 21 | 385 | |
| [exe.dev](https://exe.dev/docs/billing/personal.md) | flat | 75 | 315 | |
| [Northflank](https://northflank.com/pricing) | 0.01667 · 0.00833 | 21 | 340 | |
| [Daytona, may be reclaimed](https://www.daytona.com/pricing) | 0.0353 · 0.0113 | 29 | 521 | |
| [Cloudflare](https://developers.cloudflare.com/containers/platform/pricing/) | 0.072 · 0.009 · $5 | 40 | 694 | 19 / 290 |
| [GitHub's sandbox](https://docs.github.com/en/billing/concepts/product-billing/cloud-and-local-sandboxes) | 0.0864 · 0.0108 | 41 | 809 | |
| [Fly Sprites](https://fly.io/pricing/) | 0.0385 · 0.021875 | 43 | 834 | 32 / 617 |
| [E2B](https://e2b.dev/pricing) | 0.0504 · 0.0162 · heavy $150 | 37 | 869 | |
| [Docker, cloud](https://www.docker.com/c/sbx-promo/) | 0.07, 2 GB with each | 45 | 874 | |
| [Modal](https://modal.com/pricing) | 0.071 · 0.024 · $30 credit | 27 | 1,034 | 7 / 635 |
| [AWS AgentCore](https://aws.amazon.com/bedrock/agentcore/pricing/) | 0.1276 · 0.0169 | 62 | 1,218 | 26 / 501 |
| [Vercel](https://vercel.com/docs/sandbox/pricing) | 0.128 · 0.0212 · $20 as credit | 71 | 1,347 | 34 / 628 |

Eight of these were computed a second time from the rates and agree. Shared CPU is not the same goods as reserved.

## No price to be had

Conductor (its price page leads to its home page), Coder Premium, Portkey, Teleport; the size of Devin's, Google's, Kiro's, Anthropic's and OpenAI's quotas; the machine hour of Devin and Factory; grok.com's price page (403, its documentation was read instead).

**Confidence:** high on V; medium on the platform's sums; **low on tokens for a session-hour and on what a plan carries**, where a factor of three either way is possible. The order of the table does not depend on them, its totals do.
