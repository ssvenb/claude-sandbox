**Feasibility:** no assumptions

# The user's answers, and what they change

Of 2027-01-01, to the six questions of the [index](../index.md), as the orchestrator that leads this work handed them on. They decide nothing: not Claude Code's cloud, not Docker Sandboxes, not OpenShell. What follows from them is **inference**, unless a page is named.

## The answers

| # | Question | Answer, in the user's words |
|---|---|---|
| 1 | May code and conversations lie at a vendor? | "this is fine, my bigger concern is that we cant provide the same granularity of permission, roles and orchestration" |
| 2 | Closed source for the wall around the agent, with a sign-in at Docker? | "this is also fine" |
| 3 | Which projects need NetBird or AnyConnect, which Copilot or DeepSeek? | "both is not mandatory, maybe we could build a tunnel through MCP for AnyConnect though?" |
| 4 | Which plan, and how much of its weekly limit? | "Claude Ultra and I use most of the weekly limit" |
| 5 | Is the sandbox to be given to others? | "no for now" |
| 6 | Ask Anthropic about the terms on keeping a Claude login? | "no" |
| – | Said besides | "The rented machine costs 30€ per month" |

**On 3, a reading:** "both" is taken as the VPNs **and** the other agents, as the question had these two halves.

## What changes

| Earlier | Now |
|---|---|
| Of Claude Code's cloud three gaps decide: everybody is you, no other agents, no VPN | **One decides: how finely rights, roles and orchestration can be set.** [Page 07](07-claude-cloud-roles.md#granularity) weighs the ways by it |
| Code and chats at Anthropic as a cost of tier 1 | **Falls** as an objection |
| Closed source and a sign-in as a cost of Docker Sandboxes | **Falls.** With it goes smolvm's part as the open substitute |
| A project that needs a VPN or another agent is no candidate for the cloud | **Falls** as a condition. [A tunnel](06-claude-cloud.md#vpn-tunnel) is answered as a wish |
| "The machine is owned", no cost | [€30 a month](05-costs.md#the-users-own-case) |
| Light or heavy month, which? | **Heavy, on Ultra**, with little left over. [What that means in the cloud](05-costs.md#the-users-own-case) |
| The licence bars shipping Docker Sandboxes as ours; Anthropic's terms, if others use it | **No obstacle for now.** Comes back the day it is given to others |
| Ask Anthropic whether our keeping of the login is allowed | **Not asked.** It stays a [named risk](06-claude-cloud.md#terms), of today's credential proxy and of way g, and is no open question any more |

## What it comes to

- **The worry is right.** On a subscription, nothing in Anthropic's cloud gives all that our roles and orchestrator enforce. Nearest is [way d](07-claude-cloud-roles.md#granularity), and that is an orchestrator of ours again.
- **Changing what lies below costs no granularity.** Docker Sandboxes would replace the wall and leave roles, tokens and orchestrator as they are. With the two objections to it gone, it is now the candidate that fits the user best, if the rented machine has KVM.
- **The trial of a plain project still makes sense**: it is free, and shows whether the finer control is missed in daily work.
