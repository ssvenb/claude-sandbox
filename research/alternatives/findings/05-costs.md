**Feasibility:** no assumptions

# What a month costs

Prices read 2027-01-01 on the vendors' own pages, US dollars without tax unless said. **V** = the vendor's figure, **E** = our estimate. The [profile](../plan.md#the-usage-profile) is assumed: light, 160 session-hours a month, 2 sandboxes; heavy, 1,560, 6 sandboxes.

## The answer

- **Inference decides, not the platform.** By API a heavy month is thousands of dollars of tokens; with a subscription it is $200 or so, up to limits that no vendor publishes.
- **So what matters most about a product is whether the user's own subscription works there.** In Claude Code's and Codex's clouds it does, at no charge for the machine.
- **Nothing is clearly cheaper than today.** Claude Code's cloud costs the same; most others add $20 to $1,500 a month. Two Standard seats of a Team would be less in a light month, with less use in them.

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
and that is the weakest assumption here: **if the heavy month overruns Ultra, each further session-hour costs about $5, here as anywhere.** The user's own usage page would settle it.

<a id="comparison"></a>
## All in one table

All E, added from V prices: the platform for the month, then the total **with one's own plan** ($100 light, $200 heavy) and **by API** at the middle rate.

| | Platform, light / heavy | Total with a plan | Total by API | Note |
|---|---|---|---|---|
| **claude-sandbox today**, machine owned | 0 / 0 | **100 / 200** | 800 / 7,800 | Rented instead: [€259 a month](https://www.hetzner.com/dedicated-rootserver/ax102/) (V, without tax) for 128 GB, enough for heavy. Not counted: keeping it up, which draws on the same plan (715 commits in the 8 days to 2027-01-01) |
| *Tier 1* | | | | |
| **Claude Code, cloud** | 0 / 0 | **100 / 200** | not offered | VM 4 vCPU, 16 GB |
| Claude Code, self-hosted environments | in the seats | 50 / 150 to 250 | not compared | 2 seats at least: two Standard; Premium with Standard, or two Premium. Own machine |
| Claude Managed Agents | 13 / 125 | not allowed | 813 / 7,925 | Max and Ultra [bring $100, $200 of API credit](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers.md) a month, usable here. [At most 8 GB and 10 GB of disk](https://platform.claude.com/docs/en/managed-agents/cloud-sandboxes-reference.md), less than heavy asks |
| Codex Cloud | 0 / 0 | 100 / 200 to 500 | not offered | |
| OpenAI Agents API, hosted | 230 / 2,246 | not allowed | 1,030 / 10,046 | If each 20 minutes are billed. It has [1, 4 or 16 GB](https://developers.openai.com/api/docs/guides/agents-api/environments/openai-hosted.md), so light takes 16 GB too; with 4 GB, less than the profile, 58 and 858 |
| Copilot, GitHub's sandbox | 41 / 809 | no other plan | 741 / 8,509 | Max: $100 with $200 of credits; before $12 to $18 of included compute |
| Copilot, own machine | 0 / 0 | no other plan | 700 / 7,700 | the same plan |
| Antigravity · Kiro | 0 / 0 | from 100 · 100 / 200 | not comparable | Quotas not in numbers; credits are no tokens |
| Amp, its machines | 20 / 200 | 120 / 400 | 800 / 7,800 | The plan's $20 or $200 of tokens taken off |
| Amp, own machine | 20 / 20 | 120 / 220 | 800 / 7,800 | One's own plan needs the $20 plan |
| Paradev, its cloud | 65 / 1,458 | 165 / 1,658 | 865 / 9,258 | By GB-hours |
| Paradev, own machine | 20 / 20 | 120 / 220 | 820 / 7,820 | |
| Capy | 20 / 324 | 120 / 524 | 800 / 7,924 | With a ChatGPT plan; Claude's is uncertain |
| Tembo | 60 / 367 | 160 / 567 | 799 / 8,167 | |
| Devin · Grok Build · Factory | in the plan | Devin takes ChatGPT's for the tokens | 200 and more, each | Quotas not published, beyond them API prices |
| *Tier 2* | | | | |
| Scion, OpenHands, Coder Community and the rest | 0 / 0 | 100 / 200 | 800 / 7,800 | As today. OpenHands Teams: + $500 |
| *Tier 3* | | | | |
| Docker Sandboxes, smolvm, microsandbox, local | 0 / 0 | 100 / 200 | 800 / 7,800 | SlicerVM: + $25 |
| Docker Sandboxes, cloud | 45 / 874 | 145 / 1,074 | 845 / 8,674 | |
| exe.dev | 75 / 315 | 175 / 515 | 875 / 8,115 | Heavy: 64 GB shared by 6 sandboxes |
| *Tier 4* | | | | |
| agentgateway, the openconnect container | 0 / 0 | 100 / 200 | 800 / 7,800 | |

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
