**Feasibility:** open

# Roles and an orchestrator in Claude Code's cloud: the ways to build them

Read 2027-01-01, nothing run. It goes on from [page 06](06-claude-cloud.md), whose facts are not repeated. Nothing here is decided.

## Answer

- **Smallest way with enforced rights: one project for each role, and one gateway of ours** that holds the rights. Anthropic's coordinators are the orchestrator; no program of ours drives Claude. It rests on ASM-119 to ASM-121, none tried.
- **If the cap and events from CI must hold by themselves**, the next step is scheduled tasks as roles, started by a program of ours. That is about our orchestrator again, with less to see.
- **Not to be built before the user's trial** of a plain project (ASM-118). Without need of roles, a VPN or another agent, a plain project is enough. With such need, ours does more today than either way.

## The ways

Enforced: by something the session does not control. Roles' rights means what each may do at GitHub.

| | Rights enforced | Lead starts · reads · messages · waits | Cap | CI and reviews arrive | Subscription | We write |
|---|---|---|---|---|---|---|
| **a. One project, as shipped** | **No** | yes · yes · yes · yes | told | pull request's own | yes | nothing |
| b. Roles as subagents, skills, plugins | **No** | within one session | told | as a | yes | texts |
| c. Our MCP server as a connector, one project | **Only what holds for every role** | as a | told | as a | yes | the server |
| **c′. A project for each role, and our gateway** | **Yes**, by environment | yes · what is reported · yes · by reply | told | by asking the gateway | **yes** | **the gateway** |
| d. Scheduled tasks as roles, our orchestrator outside | **Yes**, by environment | yes · what is reported · yes · yes | **enforced** | **yes** | yes, sign-in every 30 days | gateway, MCP server, a driver |
| e. Self-hosted environments, our sandbox below | **Yes**, by container, each session proved | as a, c′ or d | as there | as there | **Team**: [from $50](05-costs.md#comparison) | a runner image, little else |
| f. Claude Managed Agents | **Yes**, by API | yes · yes · yes · yes | ours | ours, by API | **No**: API prices | an application |
| g. A project's threads in our containers, by Remote Control | **Not yet**: the login lies inside | yes · yes · yes · yes | **enforced**, by machine | not found | yes | little |

### a. One project, as shipped

A "role" is a sentence: "start a thread that reviews #12, with a smaller model, and changes nothing". Model and effort can differ. Threads share one environment, the same connectors, and your GitHub. They run in [auto mode](https://code.claude.com/docs/en/claude-projects.md#unblock-a-thread-waiting-on-approval): a classifier blocks what looks dangerous or what you forbade in the chat, a guardrail. And [a reviewer cannot approve](06-claude-cloud.md#github).
Branch rules at GitHub, which you do not bypass, keep `main` safe. They cannot tell a reviewer from a coder.

### b. Roles as subagents, skills or plugins

A good place for **briefings**. Files in `.claude/agents/` load in sessions and threads, with a model, an effort and a tool list of their own. But a subagent lives [inside one session](https://code.claude.com/docs/en/sub-agents.md), in the same VM with the same GitHub access: with Bash it can do whatever the session can. Without Bash it is a true reader, which fits a reviewer who runs no tests.

### c. Our MCP server as a connector

The server can merge with our App's token only if approved and green, and keep a cap on what goes through **it**. But a connector has **one identity for the account** and every thread of a project has it. So a coder's thread can call the reviewer's tool. Two connectors, one for each role, do not help: threads get both.
And as long as the repository is in the Claude GitHub App, a session can push and merge past our server.

<a id="recommended"></a>
### c′. A project for each role, and our gateway (recommended, if any)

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
2. **The Claude GitHub App is not installed on the repository.** The setup script points `git` and a small command at the gateway. It speaks git over HTTPS and passes on GitHub's API, adding the token that our App mints for that role: the coder's may write, the reviewer's may review, the lead's may read.
3. Creating the integration branch and merging are calls for the lead's key alone, with today's checks. Allowed paths can be checked **at the gateway**: a wall, where ours is a guardrail today.
4. You talk to the lead. It [messages the other projects](https://code.claude.com/docs/en/claude-projects.md#message-another-project) and their coordinators reply. You allow each pair once; coder to reviewer stays denied.

| | |
|---|---|
| **Enforced** | What each role may do at GitHub: read, push, review, merge. Which private paths it may ask |
| **Only told** | The cap. That the coder tells the truth about its work. That the lead asks for a review, though the gateway refuses a merge without one |
| **Lost against ours** | Other agents; the VPN but for single calls; demo, VS Code; reading a session's whole conversation from the lead; ending one. CI results by themselves: [auto-fix needs the Claude App](https://code.claude.com/docs/en/claude-code-on-the-web.md#auto-fix-pull-requests), so a thread has to ask the gateway and wait |
| **Lost against a plain project** | The repository's `CLAUDE.md` [at the start](https://code.claude.com/docs/en/claude-projects.md#decide-which-repositories-to-add), auto-fix, the pane of changes, "ready for review": all hang on a repository added to the project |
| **Costs** | No new bill. Each coordinator uses the plan too, so limits come sooner still. A public name and certificate |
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
| Read | **No documented way from outside.** The session reports: by a tool of ours, or a `Stop` hook that [posts its last message](https://code.claude.com/docs/en/self-hosted-environments-testing.md), as Anthropic's own test recipe does for self-hosted ones |
| Lead waits | A connector's [MCP task](https://code.claude.com/docs/en/mcp.md#mcp-tasks-in-the-cloud), or calls under five minutes (ASM-123) |
| Cap | Ours: only we hold the start tokens |
| Stop, delete, answer a question | **Not found**, but by hand in the web UI |

The repository attached is a small one of ours that carries `.mcp.json`, the hooks and `CLAUDE.md`. They load because it is the only one attached; the real one comes through the gateway. Hooks are a guardrail: the agent can work around them.

**Against c′:** a hard cap, CI events by themselves, and a ticket that names the run. **Price:** a new driver, a Claude login on our machine renewed by hand every 30 days, two interfaces in preview, no reading and no ending. It is our orchestrator with a blinder back end.

### e. Self-hosted environments with our sandbox below

**The cleanest base, and the only one that proves the session**: each has a [signed token with session and environment](https://code.claude.com/docs/en/self-hosted-environments-identity.md) that our services can check, and [model access by a token for that session](https://code.claude.com/docs/en/self-hosted-environments.md#network-paths), so no Claude login in the container. One environment for each role, one container for each session, our image, VPN, Docker and short GitHub tokens. `claude -p --environment` starts sessions from a script.
**Against it:** a Team plan (two seats at least), beta, transcripts still at Anthropic, and we run everything we run now but the web UI. The [environment's secret](https://code.claude.com/docs/en/self-hosted-environments-deploy.md#harden-your-deployment) must not lie where sessions run. Projects there load no repository skills.

### f. Claude Managed Agents, or the Agent SDK

**The best base for roles, and the wrong bill.** An [agent](https://platform.claude.com/docs/en/managed-agents/overview.md) is a role: model, prompt, tools that can be [switched off](https://platform.claude.com/docs/en/managed-agents/permission-policies.md) by the server. A session takes [a GitHub token that we mint](https://platform.claude.com/docs/en/managed-agents/github.md). Start, read, message, interrupt and delete by API, [changes by webhook](https://platform.claude.com/docs/en/managed-agents/webhooks.md), and sandboxes [on our own machine](https://platform.claude.com/docs/en/managed-agents/self-hosted-sandboxes.md) with VPN and Docker.
**Price:** tokens by API, [$813 a light and $7,925 a heavy month](05-costs.md#comparison) by our estimate, less the $100 or $200 of API credit that Max and Ultra bring. And no finished web UI for coding.
**The Agent SDK** is Claude Code's loop as a library on one's own machine: what claude-sandbox does already, with no cloud in it.

### g. A project's threads in our containers, by Remote Control

Not asked for, but near: on **every** paid plan, a project can run a thread [on your computer](https://code.claude.com/docs/en/claude-projects.md#run-a-thread-on-your-own-computer) through `claude remote-control`, with that machine's hooks, rules, MCP servers and network. Put it in a container of ours for each role, with that role's GitHub token and VPN, and [`--capacity`](https://code.claude.com/docs/en/remote-control.md#start-a-remote-control-session) is a true cap. Anthropic's UI and coordinator, our wall.
**What breaks it today:** it needs a [full sign-in](https://code.claude.com/docs/en/remote-control.md#requirements) in the container, no setup token and no `ANTHROPIC_BASE_URL` of ours, which is how our credential proxy works. So the Claude login would be the agent's: against SEC-09, and **with it a coder can message any other role's session**. The rights fall with that.
It holds only if a proxy that opens TLS adds the login outside (**ASM-124**). If that works, this is the way to less code of ours **without** giving up VPN, Docker and roles. It does not get rid of the machine.

## Recommendation

1. **The user tries a plain project first** (ASM-118, no code). Expect the reviewer to comment, not approve.
2. **If a plain project is good but for the rights:** ASM-119, -120 and -122 by hand in an hour or two on the account, with any small HTTPS server. Only if they hold, the gateway (ASM-121), and c′.
3. **If the VPN and Docker at home must stay:** ASM-124, and way g. It is the better fit for what sets ours apart.
4. **Way d only if** the cap and CI events turn out to be missed. Way e if a Team plan is there anyway. Way f not on a subscription.

*Trade-off:* c′ gives up our orchestrator, web UI and sandbox for a gateway, and with them the other agents, the demo and the VPN's ports. It builds on a public beta that one vendor may change. Ours stays the only way with everything.

<a id="impossible"></a>
## What stays impossible on a subscription, hosted by Anthropic

- Another agent than Claude as a session.
- A VPN's network in the sandbox; only single calls through a server of ours.
- A proof of **which session** calls.
- Rights for each role **within one project**.
- Reading or ending a session by a documented interface from outside.
- A demo or a port of the VM for the user.
- Code and conversations kept at home.

## Assumptions

| | What | Who can test it |
|---|---|---|
| ASM-119 | The environment's key reaches our server, from sessions and threads, and no other environment's | the **user**, on their account ([page 06](06-claude-cloud.md#assumption)) |
| ASM-120 | Projects message and answer each other without a hand | the **user** |
| ASM-121 | A gateway gives each role its own rights for `git` and `gh` | a **PoC engineer**, no Claude account needed |
| ASM-122 | A session cannot write to a public repository that the Claude App is not on | the **user** |
| ASM-123 | A lead in a scheduled task is woken by an MCP task, and a session by the CLI | the **user** |
| ASM-124 | Remote Control works with the login outside the container | a **PoC engineer**, with a login the user gives for it |

**Open questions, for the user:** may a part of ours be reached from the internet, against SEC-96 as it stands? Is the aim to run less code of ours (g), or no machine of ours (c′)? They lead to different ways.

**Confidence:** high on what is documented and on which ways enforce nothing; medium on c′, which puts documented parts together in a way no page describes; medium on g; low on how well coordinators work with each other.
