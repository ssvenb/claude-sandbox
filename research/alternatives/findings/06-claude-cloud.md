**Feasibility:** open

# Claude Code's cloud in depth: what it lacks, what extends it, our MCP servers

Read 2027-01-01, in Anthropic's documentation of that day; ours at `1afcdaf0`. Nothing was run. How roles and an orchestrator could be built there is on [page 07](07-claude-cloud-roles.md). "Not found" means not in that documentation, all of whose pages on [code.claude.com](https://code.claude.com/docs/llms.txt) were searched.

Words: a **cloud session** is one Claude Code in a VM of Anthropic's. A **project** has one conversation (the coordinator) that starts **threads**, each a cloud session. An **environment** is a saved setting for sessions: network, variables, secrets, setup script.

## In short

- **The gap that counts for the user is how finely rights, roles and orchestration can be set** ([answers](08-users-answers.md)). Every session acts on GitHub **as you**, whatever its role, and nothing but the coordinator's goodwill limits what it starts. Item by item: [page 07](07-claude-cloud-roles.md#granularity). No other agents and no VPN are gaps too, but not mandatory for the user.
- **It is extensible, less so in projects.** A project's threads ignore a repository's MCP servers, hooks and permission rules. They take `CLAUDE.md`, the repository's skills, the project's environment, and the connectors, plugins and skills of the whole account.
- **Our own MCP servers: yes**, over HTTPS on the public internet. They can tell which **environment** calls, and so which role if each role has its own. No documented way tells them which **session** calls.

<a id="gap"></a>
## The gap, capability by capability

**What the user minds most comes in the rows on roles, GitHub, the lead, the cap, CI and merging.** ● as shipped · ◐ in part · ＋ only with something of ours added · ○ no. Ours is from the component's README unless linked.

| What claude-sandbox does | There | How, or why not |
|---|---|---|
| Claude Code on the subscription | ● | ["No separate charge" for the VM](https://code.claude.com/docs/en/claude-code-on-the-web.md) |
| Copilot CLI, DeepSeek Harness (`agents/`) | ○ | Claude alone. Another CLI could be installed in the VM as a tool, but not as the session's agent (inference) |
| Model and effort for each role | ◐ | [One setting for a project's threads](https://code.claude.com/docs/en/claude-projects.md#project-settings-reference), another by asking; [one for each scheduled task](https://code.claude.com/docs/en/routines.md#create-from-the-web) |
| A briefing for each role | ◐ | Project instructions, [16,000 characters](https://code.claude.com/docs/en/claude-projects.md#give-a-project-standing-context). All seven example roles fit, `lead` with 15,965 only just |
| **What a role may do at GitHub** (read, write, review, merge) | **○, ＋** | [Below](#github) |
| Which files a role may push | ○, ＋ | No such limit found. **Ours is a guardrail too** (SEC-25, SEC-31) |
| GitHub App tokens, an hour long | ◐ | Better hidden: [the credential never enters the VM](https://code.claude.com/docs/en/cloud-environments.md#github-proxy). But it is yours, not an App's with a role's permissions |
| A lead starts, reads, messages, waits for sessions | ● in a project | [The coordinator does](https://code.claude.com/docs/en/claude-projects.md#how-a-project-is-organized) |
| A cap on sessions at once | ○ | Told to it: ["isn't a hard cap"](https://code.claude.com/docs/en/claude-projects.md#tune-how-claude-runs-a-project). Ours is checked outside the agent |
| CI results and reviews as messages | ◐ | [Auto-fix](https://code.claude.com/docs/en/claude-code-on-the-web.md#auto-fix-pull-requests): failed checks and review comments, to the session of that pull request; a project's thread also says when the checks pass. For a reviewer on a push, or a branch without a pull request: not found |
| Integration branch, merge only if approved and green | ○, ＋ | Claude can be told to. Nothing checks it but the branch rules at GitHub |
| NetBird, AnyConnect, private hosts | ○, ◐ ＋ | No VPN found in hosted environments; Anthropic sends one to [one's own machine](https://code.claude.com/docs/en/claude-projects.md#run-a-thread-on-your-own-computer) for "an API behind your VPN". [Not the one the sandbox runs on](#vpn-tunnel). Single HTTPS calls through a server of ours |
| Google credentials | ◐ | As a [network secret](https://code.claude.com/docs/en/cloud-environments.md#add-network-secrets), whose types include [a service account's **key**](https://claude.com/docs/claude-tag/admins/add-connections.md). Ours needs no key. Interactive SSO: no |
| API keys outside the sandbox | ● | Network secrets, added after the request has left the VM. By host; ours also by path and method |
| Docker, compose, a database | ● | [Docker, PostgreSQL, Redis in the image](https://code.claude.com/docs/en/cloud-environments.md#installed-tools) |
| A dev server, a browser for the agent | ● | The agent starts the server itself; Chrome is installed |
| The demo, opened by the user | ○ | No way to a port of the VM found |
| VS Code on the session's files | ○ | Not found. [A diff with comments on lines](https://code.claude.com/docs/en/claude-code-on-the-web.md#review-changes) instead |
| Chat, questions, phone | ● | With apps and push messages, more than ours |
| Diagrams | ◐ | Mermaid in the web chat: not found. Pages as [artifacts](https://code.claude.com/docs/en/artifacts.md) |
| KVM, a GCP VM with it (`gcp-vm`) | ○ | Not found; Google's API itself is reachable |
| `/data` across sessions | ◐ | A project's files and memory |
| A session outlives a restart | ◐ | The conversation stays. The VM [pauses after minutes, may be reclaimed](https://code.claude.com/docs/en/claude-code-on-the-web.md#environment-expired); then work not pushed is gone |
| Size | ◐ | [4 vCPU, 16 GB, 30 GB of disk](https://code.claude.com/docs/en/cloud-environments.md#resource-limits), not to be raised |
| Open internet | ● | [Full, a list, or none](https://code.claude.com/docs/en/cloud-environments.md#access-levels), all through Anthropic's HTTP and HTTPS proxy. UDP or other TCP: not found |
| Data on one's own machine | ○ | [Transcripts at Anthropic](https://code.claude.com/docs/en/data-usage.md), 30 days, or 5 years if training is allowed. Traffic is logged |
| Repositories not on GitHub | ○ | [No push back](https://code.claude.com/docs/en/claude-code-on-the-web.md#limitations) |

<a id="github"></a>
### The gap that decides: everybody is you

**Facts.**

- The proxy ["doesn't limit which branches a push can update"](https://code.claude.com/docs/en/cloud-environments.md#github-proxy); GitHub's rules do, and [a rule that you can bypass blocks nothing](https://code.claude.com/docs/en/security.md#cloud-execution-security).
- Requests go out "with your real credentials". Pull requests of scheduled tasks [carry your GitHub user](https://code.claude.com/docs/en/routines.md#create-a-scheduled-task).
- The Claude GitHub App has [contents, pull requests and workflows, each read and write](https://code.claude.com/docs/en/github-actions.md#github-app-permissions), administration only read, and "doesn't let you accept a subset".
- GitHub lets [nobody approve their own pull request](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/approving-a-pull-request-with-required-reviews).

**Inference** (medium to high; ASM-122 tests the second):

1. **A reviewer thread cannot approve what a coder thread opened**: both are you. It can only comment. Our flow of two Apps is not there as shipped.
2. **Worse, a thread could approve as you** what someone else opened, such as our own App. Here that is the code owner's approval, which `main` asks for. In claude-sandbox no agent ever holds your identity at GitHub.

<a id="keep-out"></a>
So for roles no session may reach the repository by your GitHub access, but only another way ([page 07](07-claude-cloud-roles.md#recommended)). That takes **two conditions**, by [how GitHub is connected](https://code.claude.com/docs/en/claude-code-on-the-web.md#github-authentication-options):

- **The Claude GitHub App is not installed on the repository**, and
- **GitHub is connected through that App, not by `/web-setup`.** That command hands over your `gh` token, and sessions then reach "any repository your `gh` token can access, whether or not the Claude GitHub App is installed". Running it later [replaces the App's connection](https://code.claude.com/docs/en/web-quickstart.md#connect-from-your-terminal), and so undoes the first condition without a word about roles.

A project's threads need the App for each repository they clone; sessions and scheduled tasks do not.

<a id="extension-points"></a>
## What extends it, and where it reaches

"Session" is one you start yourself or a scheduled task, **on one repository**. Hosted by Anthropic unless said.

| Extension point | Session | Project's thread | What it can and cannot |
|---|---|---|---|
| `CLAUDE.md`, `.claude/rules/` | yes | yes, [each repository's](https://code.claude.com/docs/en/claude-projects.md#what-threads-pick-up-from-your-repositories) | Advice, enforces nothing |
| Skills, subagents, commands in the repository | yes | yes, [with exceptions](https://code.claude.com/docs/en/claude-projects.md#threads-that-skip-repository-skills) | A subagent's [`tools`](https://code.claude.com/docs/en/sub-agents.md#supported-frontmatter-fields) really lacks the others. With Bash it can do what the session can |
| **MCP in the repository's `.mcp.json`** | yes, [without a prompt](https://code.claude.com/docs/en/mcp.md#project-scope) | **no** | Connects from the VM |
| **MCP as a connector of the account** | yes; chosen for each [scheduled task](https://code.claude.com/docs/en/routines.md#connectors) | **yes, the same for all** | Connects from Anthropic. In auto mode [used without asking](https://code.claude.com/docs/en/permission-modes.md) unless set to "Always ask" |
| Hooks in `.claude/settings.json` | yes, also [HTTP hooks](https://code.claude.com/docs/en/hooks.md#http-hook-fields) | **no** | `SessionStart`, `Stop` and the rest |
| Permission rules there | `deny` and `ask` yes, [`allow` no](https://code.claude.com/docs/en/cloud-environments.md#what-carries-over-from-your-setup) | **no** | A rule on `Bash(git push *)` is no wall against a script (inference) |
| Any of these three with **two repositories** | **no** | no | Lost also when one is added later |
| **Plugins** | [the account's](https://code.claude.com/docs/en/plugins/install.md) | [the account's](https://code.claude.com/docs/en/claude-projects.md#get-skills-plugins-connectors-and-tools-into-threads) | Skills, hooks and MCP servers in one, so a way to bring both into threads (inference; [plugin servers run in cloud sessions](https://code.claude.com/docs/en/mcp.md#plugin-provided-mcp-servers), hooks in threads are not named). The same for all roles. A marketplace named in the repository is **not** added |
| Organisation's managed settings | Team, Enterprise | not said | Rules from outside the repository. Not on Pro, Max, Ultra |
| Setup script | yes | yes | As root, before Claude starts; cached if under five minutes |
| Environment variables | yes | yes | Readable by the agent: no secrets |
| **Network secrets** | yes | **yes** | By host; **never for GitHub** |
| Network list | yes | yes | Enforced outside the VM. Connectors and GitHub pass it by |
| GitHub: another App or token | partly | needs the [Claude App](https://code.claude.com/docs/en/claude-projects.md#set-up-github-access) | A `GH_TOKEN` of yours is passed on, readable; GraphQL [is refused](https://code.claude.com/docs/en/cloud-environments.md#github-proxy) all the same |
| [Scheduled tasks](https://code.claude.com/docs/en/routines.md) (once "routines"; research preview) | each run is one | can run as threads | Own prompt, model, environment, connectors. Started by time, GitHub (pull request, release, issue; not CI) or [HTTP](https://platform.claude.com/docs/en/api/claude-code/routines-fire.md), always as a **new** session |
| CLI: [`claude --cloud`](https://code.claude.com/docs/en/claude-code-on-the-web.md#send-follow-ups-from-the-cli) | starts, and messages a running one | not said | Reading: [`claude --teleport <id>`](https://code.claude.com/docs/en/claude-code-on-the-web.md#continue-a-cloud-session-in-your-terminal) copies the conversation into a terminal, [`/schedule`](https://code.claude.com/docs/en/routines.md#manage-scheduled-tasks-from-the-cli) has Claude read the log of a task's run. [Neither is made for a program](07-claude-cloud-roles.md#reading). Ending: not found |
| [Messages between sessions](https://code.claude.com/docs/en/cross-session-messaging.md) | receives; **cannot answer** another machine | not said | |
| [Messages between projects](https://code.claude.com/docs/en/claude-projects.md#message-another-project) | – | the coordinators, **with replies** | Each pair allowed by you once |
| [Channels](https://code.claude.com/docs/en/channels.md), [MCP events](https://code.claude.com/docs/en/mcp.md#subscribe-to-events-from-an-mcp-server) | **no** | **no** | Local sessions only |
| [Remote Control](https://code.claude.com/docs/en/remote-control.md) | – | **yes: a thread on your machine** | There hooks, rules and MCP of that machine do apply. [Not on the sandbox's own host](#vpn-tunnel) |
| [Self-hosted environments](https://code.claude.com/docs/en/self-hosted-environments.md) (beta) | Team, Enterprise | yes, [without repository skills](https://code.claude.com/docs/en/claude-projects.md#threads-that-skip-repository-skills) | Our machine, image and network |
| [Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview.md) | – | – | Starts no cloud session (not found); it is a loop on one's own machine |

<a id="mcp"></a>
## MCP servers on our own machine

**Yes, in two ways.**

| | A. From the VM | B. As a connector |
|---|---|---|
| Where it is named | The repository's `.mcp.json`, or a plugin of the account; or no MCP at all, a command that calls our server | claude.ai, for the account |
| Reaches a project's threads | `.mcp.json` no; **a plugin** (inference) **and a command yes** | yes |
| Who connects | The VM, through its network list | [Anthropic's servers](https://claude.com/docs/connectors/custom/add-unlisted.md), past the list |
| Transport | [HTTP (streamable); SSE deprecated; WebSocket; stdio in the VM](https://code.claude.com/docs/en/mcp.md#installing-mcp-servers) | HTTP; a URL ending in `/sse` the old way |
| Must be public | HTTPS, a domain | HTTPS, port 443 |
| Firewall by address | Source addresses not found | [Two ranges](https://platform.claude.com/docs/en/api/ip-addresses.md), "all Anthropic customers share" them |
| How it signs in | **A network secret**, added outside the VM (that it reaches Claude Code's own MCP requests: **ASM-119**) | OAuth, or [up to four fixed headers](https://claude.com/docs/connectors/custom/add-unlisted.md#authenticate-with-request-headers) |
| mTLS | No: [client certificates are ignored](https://code.claude.com/docs/en/cloud-environments.md#what-carries-over-from-your-setup) from a repository's settings | Not found |
| **Who the server sees** | **The environment** | **The account**, one identity for all roles |
| Without a public address | [MCP tunnels](https://platform.claude.com/docs/en/agents-and-tools/mcp-tunnels/claude-enterprise/overview.md): Enterprise only, on request | the same |

### Which session is calling?

**Not to be proved, as documented.** A session knows [its own ID](https://code.claude.com/docs/en/cloud-environments.md#link-output-back-to-the-session) and can send it; so can it send another's. Tokens that a server can check exist for **self-hosted** environments only; those of hosted sessions are ["signed by a different key set"](https://code.claude.com/docs/en/self-hosted-environments-identity.md#token-format), for which no way to check them was found.

**What works instead** (inference): **one environment for each role, each with its own key.** The key never enters the VM, so the agent can use it but not hand it on. Our rights hang on roles, so this is enough for them. What hangs on the single run is lost: its own branch, its routes at the credential proxy (SEC-15).
For sessions that **we** start, a single-use ticket in the first message gives the run back; it is as good as the key `container@<run>` today, which the agent holds too.

### Limits

| | |
|---|---|
| A call without an answer or progress | [5 minutes over HTTP and for connectors](https://code.claude.com/docs/en/mcp.md#time-limits-on-mcp-tool-calls); 60 s to begin answering. Both can be raised. **Ours waits up to 10 minutes** (ORC-100) |
| A long call | In the background after 2 minutes. [MCP tasks](https://code.claude.com/docs/en/mcp.md#mcp-tasks-in-the-cloud) up to 7 days, over connectors, in sessions and scheduled tasks; **projects' threads are not named** |
| An answer's size | [25,000 tokens; 16 MiB stops the request](https://code.claude.com/docs/en/mcp.md#mcp-output-limits-and-warnings) |
| Server to agent, unasked | No: channels and events are local |
| A port, a stream, SSH | Not with MCP: calls and answers only |
| Delay | No figure found. Each call crosses the internet twice |

### A way to our VPNs and private hosts

**Possible, one call at a time** ([in detail for AnyConnect](#vpn-tunnel)): our server asks the private host and gives back the answer. Good for an HTTP API, a query, a log. Not for a database client, SSH, or a test suite that needs the network.

**What it does to our [security model](../../../spec/SECURITY.md)** (inference, high):

- **A first door from the internet.** Today no service can be reached from another machine (SEC-96). This would be a new part at the edge with no other task, never one of today's services opened up. It would need the user's decision and a change of that requirement.
- **Who calls is as hostile as today's container** (SEC-02, SEC-08), but the wall around it is Anthropic's, and the role's key lies with Anthropic.
- **A weaker caller:** a role, not a run; a long-lived key in place of the run's own.
- **The server must never repeat a request's headers**: a session can ["read it if the API repeats it"](https://code.claude.com/docs/en/cloud-environments.md#add-network-secrets).
- **Whatever it offers, the role has**, prompt injection included: named hosts, methods and paths only, never a general tunnel.
- **Answers leave the house.** What a private host says is then in a transcript at Anthropic. It is today too, as the model reads it, but there it is also kept.

<a id="vpn-tunnel"></a>
### A tunnel through MCP for AnyConnect?

The user's question of 2027-01-01; a wish, no condition. **Short answer: a tunnel no, a window yes. Not worth building by itself.** If the gateway of [way c′ or d](07-claude-cloud-roles.md) is ever built, it is a small addition there.

**How** (inference): an AnyConnect client in a container beside our server, such as [wazum/openconnect-proxy](04-parts.md), and tools that go through it.

| Wanted | By an MCP tool | By the gateway as a plain HTTPS address |
|---|---|---|
| An HTTP API, a wiki, a log | Yes, [25,000 tokens an answer](#limits) | Yes, with `curl` too |
| A database | A tool that runs one query | No |
| A command by SSH | A tool that runs one command and returns its output | No |
| `git clone` from a private host | No | **Likely**, if the host speaks HTTPS: the gateway answers under its own public name |
| `docker pull` from a private registry | No | Perhaps, the same way; the VM's Docker daemon would have to get the key added too |
| A port, a stream, a debugger, tests against a private database | **No** | **No** |

**Does anything documented allow more?** No.
- **Facts.** The VM's way out is [an HTTP and HTTPS proxy of Anthropic's](https://code.claude.com/docs/en/cloud-environments.md#security-proxy), which may [open TLS itself](https://code.claude.com/docs/en/errors.md#host-not-allowed-in-a-cloud-session). Proxy variables in a repository's settings [are ignored](https://code.claude.com/docs/en/cloud-environments.md#what-carries-over-from-your-setup). A setting that sends an environment's traffic through a host of ours: not found.
- **Inference.** A program that wraps TCP in HTTPS or a WebSocket to our host might pass (**ASM-125**) and would give ports. It is nowhere allowed or refused in so many words, passes a proxy meant for "abuse prevention", and may end any day. Nothing to build on.

**Securing it, and our security model** (inference): a role's key for each call; a fixed list, on our side, of hosts, methods and paths, of queries by a read-only user, of named commands. Never a free host, query or shell: what the server may, an agent misled by a text it read may too.

- **Better than today in one point:** the VPN's session cookie would stay with us. Today it enters the agent's container, the one exception of SEC-10.
- **Worse in two:** the first door from the internet (SEC-96), now one that leads into somebody else's network; and answers from there are kept in transcripts at Anthropic. The user accepts a vendor for their own code; whether the VPN's owner does is another matter.

**What needs no code, but another place:** for a task that needs the VPN, a project can run that thread [on a computer of the user's](https://code.claude.com/docs/en/claude-projects.md#run-a-thread-on-your-own-computer) where the VPN is up. Anthropic names this case. Such a thread works with that computer's files and tools, in auto mode, in no container of ours.

- **Never directly on the machine that runs claude-sandbox** (inference, high). The agent would stand on the host's side of the only boundary there is (SEC-01). As the user who runs the sandbox it could have `run.sh --export` write out the secrets of **all** authentications (SEC-136, SEC-137), the GitHub Apps' private keys and the AnyConnect password among them, and ask the broker for the driver's token (SEC-125). That undoes SEC-09 and every right by role. Another user on that machine narrows this, but still leaves an agent on the host.
- **On another machine that holds nothing of the sandbox**, or in a container of its own as in [way g](07-claude-cloud-roles.md), with the VPN inside. There the agent still reaches the Claude login, **and so the account's other sessions**, and all of the VPN. So for single tasks, and not beside roles that rest on the cloud's sessions being kept apart.

### What of ours could be offered

| Part | As it is? | What is missing |
|---|---|---|
| `plugins/orchestrator`'s MCP server | No | It speaks stdio, and our sealed protocol behind it. The tools' contract (`src/services/delegation`) can stay; HTTP and sign-in are new |
| `drivers/orchestrator` | Half | Its checks (roles, cap) and events yes. What starts and reads sessions is made for our containers |
| `src/services/poll`, the `github.*` events | **Yes** | Somebody to hand them to |
| `plugins/token-auth`, `src/services/credentials` | **Yes** | Minting a role's token is the heart of any gateway |
| `plugins/github`'s branch and merge operations | **Yes** | Behind a new door |
| `src/services/credproxy` | The idea | Its rules (host, path, method, add a credential) are what a gateway does. Its routes belong to one run and come through our tunnel |
| `plugins/vpn` | Half | The connection yes, without an agent's container |
| `dev-server`, browser tools | Not needed | Both are in the VM |
| `web`, demo, `vs-code` | No | They show our containers |

<a id="terms"></a>
## What the terms say

**Facts.**

- [Consumer terms](https://www.anthropic.com/legal/consumer-terms) (Pro, Max, Ultra; in force since 2025-10-08): no access "through automated or non-human means, whether through a bot, script, or otherwise", **except** by API key "or where we otherwise explicitly permit it". No scraping. The account is for nobody else.
- **Explicitly documented for scripts:** [`claude -p "…" --cloud <id>` "from a CI script"](https://code.claude.com/docs/en/claude-code-on-the-web.md#send-follow-ups-from-the-cli); [starting a scheduled task by HTTP](https://platform.claude.com/docs/en/api/claude-code/routines-fire.md) from "CI pipelines, and internal tools", on the subscription.
- Such a script needs a full sign-in, [at most 30 days long](https://code.claude.com/docs/en/self-hosted-environments-testing.md#authenticate-from-ci): "There is no long-lived CI token for this today."
- Plan limits ["assume ordinary, individual usage"](https://code.claude.com/docs/en/legal-and-compliance.md). The [usage policy](https://www.anthropic.com/legal/aup) (2026-12-08) bars "services that route requests through consumer subscriptions".

**Inference** (medium, no legal advice). For one user on their own account:

| Way | |
|---|---|
| Projects used by hand, with a server of ours beside them | Clean: only Anthropic's own apps are used, and we hold no Claude login |
| Threads in our containers, with a proxy of ours that keeps, adds and renews the Claude login (way g, ASM-124) | **Doubtful.** Developers ["may not collect, store, or intermediate Claude.ai credentials or session tokens"](https://code.claude.com/docs/en/legal-and-compliance.md#authentication-and-credential-use). Our credential proxy does so today ([survey](01-managed.md#terms)); whether one user on their own machine is meant stays open. Signed in inside the container, unchanged, it is plainly allowed, but then the rights fall |
| Our program starting scheduled tasks and sending messages by the CLI | Covered by the documentation, in both forms. Six sessions day and night may not be "ordinary" |
| Reading transcripts or ending sessions through undocumented addresses of claude.ai | Not covered. Leave it |
| The same for other people, with their logins kept by us | Barred ([survey](01-managed.md#terms)). Not planned for now |

**The user does not ask Anthropic** ([answer 6](08-users-answers.md)). So the doubtful row, which is also what our credential proxy does today, is a **named risk**: Anthropic says it may enforce these rules "without prior notice". What could be lost is the account.

## Assumptions

**ASM-119**: a network secret reaches the MCP requests of Claude Code itself, in threads too, and a session of another environment cannot get at it. Tested by the **user**, on their account.
**ASM-125**: a wrapped TCP connection from the VM to a host of ours. Tested by the **user**; worth it only if ports are missed.

**Confidence:** high on what a page says or denies; medium on "not found"; medium on each row's inference about our side.
