**Feasibility:** open

# Roles and an orchestrator in Claude Code's cloud: the ways to build them

Read 2027-01-01, nothing run. It goes on from [page 06](06-claude-cloud.md), whose facts are not repeated. Nothing here is decided.

## Answer

- **Measured by the user's concern, the granularity of rights, roles and orchestration: none on Ultra equals ours.** [Item by item](#granularity), way d comes nearest and c′ stops at the rights.
- **Smallest way with enforced rights: one project for each role, and one gateway of ours** that holds the rights. Anthropic's coordinators are the orchestrator; no program of ours drives Claude. It rests on ASM-119 to ASM-121, none tried.
- **If the cap and events from CI must hold by themselves**, the next step is scheduled tasks as roles, started by a program of ours. That is about our orchestrator again, on an interface that shows a program less.
- **Not to be built before the user's trial** of a plain project (ASM-118). Where nobody misses enforced roles, a plain project is enough. Where they are missed, ours does more today than any of these on a subscription.

## The ways

Enforced: by something the session does not control. Roles' rights means what each may do at GitHub.

| | Rights enforced | Lead starts · reads · messages · waits | Cap | CI and reviews arrive | Subscription | We write |
|---|---|---|---|---|---|---|
| **a. One project, as shipped** | **No** | yes · yes · yes · yes | told | pull request's own | yes | nothing |
| b. Roles as subagents, skills, plugins | **No** | within one session | told | as a | yes | texts |
| c. Our MCP server as a connector, one project | **Only what holds for every role** | as a | told | as a | yes | the server |
| **c′. A project for each role, and our gateway** | **Yes**, by environment | yes · what is reported · yes · by reply | told | by asking the gateway | **yes** | **the gateway** |
| d. Scheduled tasks as roles, our orchestrator outside | **Yes**, by environment | yes · what is reported, [the rest awkwardly](#reading) · yes · yes | **enforced** | **yes** | yes, sign-in every 30 days | gateway, MCP server, a driver |
| e. Self-hosted environments, our sandbox below | **Yes**, by container, each session proved | as a, c′ or d | as there | as there | **Team**: [from $82](05-costs.md#comparison) with the machine | a runner image, little else |
| f. Claude Managed Agents | **Yes**, by API | yes · yes · yes · yes | ours | ours, by API | **No**: API prices | an application |
| g. A project's threads in our containers, by Remote Control | **Not yet**: the login lies inside | yes · yes · yes · yes | **enforced**, by machine | not found | yes | little |

<a id="granularity"></a>
## How near each comes to ours, item by item

For the user this counts most ([answer 1](08-users-answers.md)). **●** enforced outside the session, **◐** in part or coarser, **○** only told, or not there. Ours from the specs; the rest from the ways below, **inference**, none tried. d, e with d's orchestrator, and c′ hold only if their assumptions do; g only with the login outside.

| What ours enforces | a. One project | c′. A project a role | d. Scheduled tasks | e. Self-hosted, with d | f. Managed Agents | g. Our containers |
|---|---|---|---|---|---|---|
| Rights at GitHub by role: read, write, review, merge (`access`, `permissions`) | ○ | ● | ● | ● | ● | ● |
| The reviewer is somebody else than the coder, so its approval counts | ○ | ● | ● | ● | ● | ● |
| Merge only into the integration branch, approved, green, unchanged since (GH-28) | ◐ branch rules | ● | ● | ● | ● | ◐ any thread may ask |
| Paths a role may push. **Ours only a guardrail** (SEC-25) | ○ | ● at the gateway | ● | ● | ● | as ours |
| **Which roles a lead may start** (`roles`) | ○ | ● pairs you allow | ● | ● | ● | ◐ folders you allow |
| **Cap on sessions** (`maxSessions`) | ○ | ○ | ● | ● | ● | ● for each machine |
| A session's branch, base and target set at its start | ○ | ○ | ◐ in the text | ◐ | ● | ○ |
| Model and effort by role | ◐ one for all | ● | ● | ● | ● | ◐ one for all |
| Another effort for one session | ◐ by asking | ◐ by asking | ○ | ● wrapper of ours | ● | ◐ by asking |
| **Events by role**: which, with what text (`triggers`) | ◐ auto-fix's two | ○ has to ask | ● | ● | ● | ○ not found |
| Read on from where one left off, wait, interrupt, stop, resume, delete | ◐ reports; stop by hand | ◐ messages | ◐ no stop, poor reading | ◐ the same | ● | ◐ as a |
| The lead steers its own sessions alone | ◐ its project | ◐ | ● | ● | ● | ◐ its project |
| Plugins, MCP servers by role | ○ account-wide | ◐ by key | ● | ● | ● | ● |
| One run apart from another of the same role (keys, routes) | ○ | ○ | ◐ a ticket | ● signed token | ● | ◐ by container |
| **Carried by Ultra** | yes | yes | yes | no, Team | no, API | yes, [terms doubtful](06-claude-cloud.md#terms) |

**Reading it.**

- **Rights can be had as fine as ours** in every way with a gateway, at paths even firmer.
- **Orchestration cannot, on Ultra.** c′ gives the rights and loses the cap, the events and the branches: coarser exactly where the user minds. d comes nearest, and is our orchestrator with a poorer back end.
- **What stays coarser in d too:** stopping and deleting a session, reading on from an index, effort for a single start, a role's identity in place of a run's.
- **f alone matches ours throughout**, at [API prices](05-costs.md#comparison): thousands of dollars in the user's heavy month.
- **Ours, on Docker Sandboxes, loses nothing in this table** ([page 03](03-foundations.md)): roles, tokens and orchestrator stay ours. If ASM-113 and ASM-114 hold, that is the cheaper way to less of our own code.

### a. One project, as shipped

A "role" is a sentence: "start a thread that reviews #12, with a smaller model, and changes nothing". Model and effort can differ. Threads share one environment, the same connectors, and your GitHub. They run in [auto mode](https://code.claude.com/docs/en/claude-projects.md#unblock-a-thread-waiting-on-approval): a classifier blocks what looks dangerous or what you forbade in the chat, a guardrail. And [a reviewer cannot approve](06-claude-cloud.md#github).
Branch rules at GitHub, which you do not bypass, keep `main` safe. They cannot tell a reviewer from a coder.

### b. Roles as subagents, skills or plugins

A good place for **briefings**. Files in `.claude/agents/` load in sessions and threads, with a model, an effort and a tool list of their own. But a subagent lives [inside one session](https://code.claude.com/docs/en/sub-agents.md), in the same VM with the same GitHub access: with Bash it can do whatever the session can. Without Bash it is a true reader, which fits a reviewer who runs no tests.

### c. Our MCP server as a connector

The server can merge with our App's token only if approved and green, and keep a cap on what goes through **it**. But a connector has **one identity for the account** and every thread of a project has it. So a coder's thread can call the reviewer's tool. Two connectors, one for each role, do not help: threads get both.
And as long as sessions reach the repository by [your GitHub access](06-claude-cloud.md#keep-out), they can push and merge past our server.

<a id="recommended"></a>
### c′. A project for each role, and our gateway (the smallest with enforced rights)

```mermaid
flowchart LR
  U["You: claude.ai or phone"]
  subgraph A["Anthropic's cloud"]
    L["Project: lead<br/>coordinator, environment lead"]
    C["Project: coder<br/>coordinator and threads, environment coder"]
    R["Project: reviewer<br/>coordinator and threads, environment reviewer"]
    P["Agent proxy<br/>adds the environment's key"]
  end
  subgraph O["Our machine"]
    G["Gateway: git, GitHub's API, merge<br/>key to role, role to rights"]
    M["Minting of GitHub App tokens<br/>as today"]
    V["Private hosts, over VPN<br/>named paths only"]
  end
  H["GitHub: repository NOT in the Claude App"]
  U --> L
  L <-->|messages and replies| C
  L <-->|messages and replies| R
  L --> P
  C --> P
  R --> P
  P -->|HTTPS, role key| G
  G --> M
  G -->|role's short token| H
  G -.-> V
```

**How it works.**

1. Each role is a project: its briefing as the project's instructions, its model and effort, and **an environment of its own with a network secret** for our gateway's host. [Threads use their project's environment](https://code.claude.com/docs/en/claude-projects.md#choose-an-environment-for-threads).
2. **No session reaches the repository by your GitHub access**: the Claude GitHub App is not installed on it, **and** GitHub is connected through that App, [never by `/web-setup`](https://code.claude.com/docs/en/claude-code-on-the-web.md#github-authentication-options), which opens every repository of your `gh` token. Without both, a session started on the repository goes past the gateway with your rights ([page 06](06-claude-cloud.md#keep-out)). The setup script points `git` and a small command at the gateway. It speaks git over HTTPS and passes on GitHub's API, adding the token that our App mints for that role: the coder's may write, the reviewer's may review, the lead's may read.
3. Creating the integration branch and merging are calls for the lead's key alone, with today's checks. Allowed paths can be checked **at the gateway**: a wall, where ours is a guardrail today.
4. You talk to the lead. It [messages the other projects](https://code.claude.com/docs/en/claude-projects.md#message-another-project) and their coordinators reply. You allow each pair once; coder to reviewer stays denied.

| | |
|---|---|
| **Enforced**, under both conditions of step 2 | What each role may do at GitHub: read, push, review, merge. Which private paths it may ask |
| **Only told** | The cap. That the coder tells the truth about its work. That the lead asks for a review, though the gateway refuses a merge without one |
| **Lost against ours** | Other agents; the VPN but for single calls; demo, VS Code; reading a session's whole conversation from the lead; ending one. CI results by themselves: [auto-fix needs the Claude App](https://code.claude.com/docs/en/claude-code-on-the-web.md#auto-fix-pull-requests), so a thread has to ask the gateway and wait |
| **Lost against a plain project** | The repository's `CLAUDE.md` [at the start](https://code.claude.com/docs/en/claude-projects.md#decide-which-repositories-to-add), auto-fix, the pane of changes, "ready for review": all hang on a repository added to the project |
| **Costs** | No new bill at first. Each coordinator uses the plan too, and the user's is nearly used up: [it may overrun](05-costs.md#the-users-own-case). A public name and certificate |
| **For Pro, Max, Ultra** | Messages between projects are on; for Team and Enterprise an owner turns them on |

**Leave "Let Claude access this project from elsewhere" off.** It would let the lead read and stop a role's threads, but it opens the project to [**all** your other projects](https://code.claude.com/docs/en/claude-projects.md#read-another-project), the coder's too.

**Not found, and it matters:** whether a coordinator, asked to set up a [scheduled task](https://code.claude.com/docs/en/claude-projects.md#how-projects-relate-to-other-claude-code-features), can give it **another role's environment**, and so its key. Part of ASM-119.

**What decides whether it holds:** the key must reach the gateway from threads (ASM-119), a session must get no other way to the repository (ASM-122), the gateway must do git and `gh` (ASM-121), and a reply must wake the lead (ASM-120).

### d. Scheduled tasks as roles, our orchestrator outside

| Need | By what, documented |
|---|---|
| A role | A [scheduled task](https://code.claude.com/docs/en/routines.md): prompt, model, effort, environment, **its own choice of connectors** |
| Start | [HTTP, a token for each task](https://platform.claude.com/docs/en/api/claude-code/routines-fire.md): answers with the session's ID. 30 an hour for each task, 100 for the account. The text arrives marked as untrusted, so the saved prompt must say to follow it |
| Message, and events from CI | [`claude -p "…" --cloud <id>`](https://code.claude.com/docs/en/claude-code-on-the-web.md#send-follow-ups-from-the-cli), on our machine, signed in |
| Read | [Two documented ways, neither made for a program](#reading). So the session reports: by a tool of ours, or a `Stop` hook that [posts its last message](https://code.claude.com/docs/en/self-hosted-environments-testing.md), as Anthropic's own test recipe does for self-hosted ones |
| Lead waits | A connector's [MCP task](https://code.claude.com/docs/en/mcp.md#mcp-tasks-in-the-cloud), or calls under five minutes (ASM-123) |
| Cap | Ours: only we hold the start tokens |
| Stop, delete, answer a question | **Not found**, but by hand in the web UI |

The repository attached is a small one of ours that carries `.mcp.json`, the hooks and `CLAUDE.md`. They load because it is the only one attached; the real one comes through the gateway. **Both conditions of c′'s step 2 hold here all the more:** a scheduled task is an ordinary session, and after `/web-setup` it needs no App to reach the real repository. Hooks are a guardrail: the agent can work around them.

**Against c′:** a hard cap, CI events by themselves, and a ticket that names the run. **Price:** a new driver, a Claude login on our machine renewed by hand every 30 days, two interfaces in preview, awkward reading and no ending. It is our orchestrator with a poorer back end.

<a id="reading"></a>
**Reading a session from outside.** Documented, with a sign-in, and what each does not give:

| | Gives | Does not give a program |
|---|---|---|
| [`claude --teleport <id>`](https://code.claude.com/docs/en/claude-code-on-the-web.md#continue-a-cloud-session-in-your-terminal) | The conversation, copied into a terminal; what was compacted only as its summary | Made for a person who goes on working there. Needs a clean checkout of the same repository and the session's branch pushed. A copy of that moment: no "what is new since", no status, no waiting. A form without a terminal, or as data: not found |
| [`/schedule`, asked about a run](https://code.claude.com/docs/en/routines.md#manage-scheduled-tasks-from-the-cli) | A task's recent runs with status; Claude reads a run's log: tool errors, refusals, the final result | Words of a model, at the price of a turn, not the conversation. For scheduled tasks' runs alone. Use by a script: not found |

So a person, or a lead on our machine, can look into a worker that reports badly. An orchestrator like ours, which reads on from an index and waits for changes, still needs the reports. The recommendation stands: what decides against d is the driver and the sign-in, not the reading.

### e. Self-hosted environments with our sandbox below

**The cleanest base, and the only one that proves the session**: each has a [signed token with session and environment](https://code.claude.com/docs/en/self-hosted-environments-identity.md) that our services can check, and [model access by a token for that session](https://code.claude.com/docs/en/self-hosted-environments.md#network-paths), so no Claude login in the container. One environment for each role, one container for each session, our image, VPN, Docker and short GitHub tokens. `claude -p --environment` starts sessions from a script.
**Against it:** a Team plan (two seats at least), beta, transcripts still at Anthropic, and we run everything we run now but the web UI. The [environment's secret](https://code.claude.com/docs/en/self-hosted-environments-deploy.md#harden-your-deployment) must not lie where sessions run. Projects there load no repository skills.

### f. Claude Managed Agents, or the Agent SDK

**The best base for roles, and the wrong bill.** An [agent](https://platform.claude.com/docs/en/managed-agents/overview.md) is a role: model, prompt, tools that can be [switched off](https://platform.claude.com/docs/en/managed-agents/permission-policies.md) by the server. A session takes [a GitHub token that we mint](https://platform.claude.com/docs/en/managed-agents/github.md). Start, read, message, interrupt and delete by API, [changes by webhook](https://platform.claude.com/docs/en/managed-agents/webhooks.md), and sandboxes [on our own machine](https://platform.claude.com/docs/en/managed-agents/self-hosted-sandboxes.md) with VPN and Docker.
**Price:** tokens by API, [$813 a light and $7,925 a heavy month](05-costs.md#comparison) by our estimate, less the $100 or $200 of API credit that Max and Ultra bring. And no finished web UI for coding.
**The Agent SDK** is Claude Code's loop as a library on one's own machine: what claude-sandbox does already, with no cloud in it.

### g. A project's threads in our containers, by Remote Control

Not asked for, but near: on **every** paid plan, a project can run a thread [on your computer](https://code.claude.com/docs/en/claude-projects.md#run-a-thread-on-your-own-computer) through `claude remote-control`, with that machine's hooks, rules, MCP servers and network. Put it in a container of ours for each role, with that role's GitHub token and VPN, and [`--capacity`](https://code.claude.com/docs/en/remote-control.md#start-a-remote-control-session) is a true cap. Anthropic's UI and coordinator, our wall. Only in the container: [started on the host itself](06-claude-cloud.md#vpn-tunnel), it would put an agent beside all our secrets.
**What breaks it today:** it needs a [full sign-in](https://code.claude.com/docs/en/remote-control.md#requirements) in the container, no setup token and no `ANTHROPIC_BASE_URL` of ours, which is how our credential proxy works. So the Claude login would be the agent's: against SEC-09, and **with it a coder can message any other role's session**. The rights fall with that.
It holds only if a proxy that opens TLS adds the login outside (**ASM-124**). **And that proxy keeps, adds and renews a Claude login, which Anthropic's terms bar developers from**: they "may not [collect, store, or intermediate](https://code.claude.com/docs/en/legal-and-compliance.md#authentication-and-credential-use) Claude.ai credentials or session tokens". Our credential proxy does it today; whether one user on their own machine is meant is [open](01-managed.md#terms), and the user does not ask Anthropic, so it would be built on a named risk. If it works out, this is the way to less code of ours **without** giving up VPN, Docker and roles. It does not get rid of the machine.

## Recommendation

After the [user's answers](08-users-answers.md), which put granularity first and make VPNs and other agents a wish:

1. **Keep our roles and orchestrator.** Nothing here replaces them at the same fineness on Ultra. To have less of our own, change what lies **below** them: [Docker Sandboxes](03-foundations.md) before any of these ways.
2. **The user tries a plain project** (ASM-118, no code): is the finer control missed in daily work? Expect the reviewer to comment, not approve. Read the usage page before and after.
3. **If it is missed, and the cloud is wanted all the same: d, not c′.** c′ is smaller, but it drops the cap and the events, which the user minds. First ASM-119, -122 and -123 by hand on the account, then the gateway (ASM-121). c′ only if rights alone are enough (ASM-120).
4. **Way g** if Anthropic's own UI over our containers is the aim (ASM-124). *Trade-off:* it rests on a proxy of ours holding the Claude login, which [the terms](06-claude-cloud.md#terms) may not allow: a risk the user knows and does not take to Anthropic, no smaller than today's; orchestration as coarse as a plain project's but for the cap; the machine, its upkeep and our containers stay; transcripts go to Anthropic.
5. **Way e** if a Team plan is there anyway. **Way f** not on a subscription.

*Trade-off:* d gives up our web UI and sandbox, and with them the demo, the ports and the full reading, but not the work on an orchestrator; c′ gives that up too. Both build on previews that one vendor may change. Keeping ours means keeping it up, and the €30 machine.

<a id="impossible"></a>
## What stays impossible on a subscription, hosted by Anthropic

- Another agent than Claude as a session.
- A VPN's network in the sandbox; only single calls through a server of ours.
- A proof of **which session** calls.
- Rights for each role **within one project**.
- Ending a session by a documented interface from outside, or [reading it as a program does](#reading): as data, from where one left off.
- A demo or a port of the VM for the user.
- Code and conversations kept at home.

## Assumptions

| | What | Who can test it |
|---|---|---|
| ASM-119 | The environment's key reaches our server, from sessions and threads, and no other environment's | the **user**, on their account ([page 06](06-claude-cloud.md#assumptions)) |
| ASM-120 | Projects message and answer each other without a hand | the **user** |
| ASM-121 | A gateway gives each role its own rights for `git` and `gh` | a **PoC engineer**, no Claude account needed |
| ASM-122 | A session cannot write to a public repository that the Claude App is not on, GitHub being connected by that App | the **user** |
| ASM-123 | A lead in a scheduled task is woken by an MCP task, and a session by the CLI | the **user** |
| ASM-124 | Remote Control works with the login outside the container | a **PoC engineer**, with a login the user gives for it |

**Open questions, for the user:** may a part of ours be reached from the internet, against SEC-96 as it stands? Is the aim less code of ours (Docker Sandboxes, or g), or no sandboxes on a machine of ours (d, c′, which still need a small one for the gateway)? They lead to different ways.

**Confidence:** high on what is documented and on which ways enforce nothing; medium on c′, which puts documented parts together in a way no page describes; medium on g and on the table of granularity; low on how well coordinators work with each other.
