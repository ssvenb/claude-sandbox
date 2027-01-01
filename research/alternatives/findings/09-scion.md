**Feasibility:** no assumptions

# Google's Scion in depth

Follow-up to the survey's row on [page 02](02-self-hosted.md), [planned](../plan.md#follow-up-scion) and read on **2027-01-01**. Source and documentation at commit `ec47c7cb` of that day, a few hours after `v0.6.0-preview.2`; the newest stable release is `v0.5.0` of 2026-12-28. Nothing was run. Ours at `fa0e4318`.
Links to the source are facts at that commit. What is ours to conclude is marked **inference**.

## In short

- **What it is:** one server program that starts coding agents in containers, each in a terminal of its own, with a web UI and a command line over it. Agents start and message each other with the same command line. In shape it is what we have.
- **Where it falls short of what the user minds most:** a role is a text with a model. **Its rights at GitHub are the project's, the same for every agent.** A lead may start any role, and the cap is the project's, not the lead's. What its own GitHub App does, a review by one of its agents included, wakes nobody.
- **Its wall is weaker than ours** as installed on one machine: Claude's login lies in the agent's container, and with Docker and a local server the agents share the host's network.
- **It would not make our code simpler in the parts that are special to us.** It could replace the web UI, the sessions and the starting of containers. Tokens by role, the orchestrator's rules, the events and the merge tool would stay ours, on an interface that changes daily.
- **Recommendation: leave it, no PoC.** Look again when [three things](#again) have come. One thing is of use now: [what its authors learned about Docker Sandboxes](#sbx).

## Its words

"Grove" is gone: it is called project now ([glossary](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/GLOSSARY.md)).

| Scion's word | What it is | Ours |
|---|---|---|
| **Hub** | The server: database, sign-in, API, web UI, secrets, who may do what | the services and `drivers/web` |
| **Runtime Broker** | What starts and stops containers for the Hub. On one machine it runs in the Hub's process | the sandbox service, the Docker broker |
| **Runtime** | Docker, Podman, Apple's containers, Kubernetes, Cloud Run, Substrate; Docker Sandboxes as an experiment | the runtime port, Docker alone |
| **Project** | A repository with its agents, settings and secrets | project |
| **Agent** | One container with one coding CLI, a home and a workspace | session, run |
| **Template** | A role: instructions, system prompt, skills, model size, thinking level | a role's briefing, model, effort |
| **Agent role** | Something else: what the agent may do **at the Hub**: `none`, `readonly`, `baseline`, `full` | `orchestrates`, in part |
| **Harness**, harness-config | The coding CLI, and how it is installed, signed in and started | `agents/` |
| **`sciontool`** | The helper in each container: first process, status, tokens | `container/` |
| **Trigger** | A rule: when this event comes, start or message an agent | a role's `triggers` |

## How it works

```mermaid
flowchart TB
  subgraph sc["Scion on one machine"]
    u1["browser, scion CLI"] --> hub
    subgraph srv["one process, as a user who may use Docker"]
      hub["Hub: web UI, API, SQLite,<br/>secrets, GitHub App key"] --> rb["Runtime Broker"]
    end
    rb -- "docker run" --> A1
    subgraph A1["container: lead, role full"]
      st1["sciontool"] --> c1["claude in tmux<br/>Claude's login, GitHub token"]
    end
    rb -- "docker run" --> A2
    subgraph A2["container: coder"]
      st2["sciontool"] --> c2["claude in tmux<br/>Claude's login, GitHub token"]
    end
    c1 -- "scion start, message, look" --> hub
    st2 -- "status" --> hub
    c2 -- "git push, gh" --> gh1(("GitHub"))
    gh1 -- "webhook, needs a public address" --> hub
  end
  subgraph our["claude-sandbox, the same run"]
    u2["browser, run.sh"] --> web2["web UI's driver"] --> svc["services, a container each"]
    svc -- "typed requests" --> br["Docker broker, root"]
    br --> B1
    br --> B2
    subgraph B1["container: lead"]
      d1["claude"]
    end
    subgraph B2["container: coder"]
      d2["claude<br/>GitHub token of the coder's role"]
    end
    d1 -- "start_session, ..." --> del["delegation service,<br/>orchestrator driver: roles, cap"] --> svc
    d1 --> cp["credential proxy<br/>holds Claude's login"]
    d2 --> cp
    cp --> an(("Anthropic"))
    d2 -- "git push, gh" --> gh2(("GitHub"))
    svc -- "polls" --> gh2
  end
```

| Step | How | Source |
|---|---|---|
| **Start** | CLI, web UI or an agent asks the Hub; the Hub settles template, secrets and broker; the broker prepares a home and a workspace and runs the container | [architecture, marked a draft of 2026-02](https://googlecloudplatform.github.io/scion/contributing/architecture/) |
| **In the container** | An image for each CLI, user `scion` with [`sudo` without a password](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/image-build/scion-base/Dockerfile#L176), the home as a folder of the host, `/workspace`, the secrets as variables or files | the same, [security](https://googlecloudplatform.github.io/scion/reference/security/) |
| **Driving the CLI** | It runs in `tmux`, with [every prompt off](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/harnesses/claude/config.yaml#L95). **A message is [pasted into the terminal](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/agent/tmuxdeliver/steps.go#L67)** and Enter pressed. Status comes back by Claude Code's [hooks](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/harnesses/claude/home/.claude/settings.json), and by the agent saying so with `sciontool status` | source |
| **Chat in the web UI** | The agent's `scion message`, not its conversation as it runs. Claude's question tool is [switched off](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/harnesses/claude/home/.claude/settings.json#L20); questions go by message | source, [messaging](https://googlecloudplatform.github.io/scion/hosted/user/messaging/) |
| **Agents and agents** | `scion start`, `message`, `look`, `stop`, `delete` from the shell, [taught by skills](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/resources/platform_skills/scion-agent-manage/SKILL.md). A lead is [told when a child changes state](https://googlecloudplatform.github.io/scion/hosted/user/messaging/), so it need not ask | source, documentation |
| **Workspace** | A clone for each agent inside its container, a git worktree for each, or one folder for all. A clone's branch is `scion/<name>`, a worktree's just the agent's name; or one named at the start | [workspaces](https://googlecloudplatform.github.io/scion/local/workspace/) |
| **Changes come back** | The agent pushes and opens its pull request with `gh`. Base and target set at the start, an integration branch, a merge tool: **not found** | the same |
| **After a stop** | Home and workspace are folders of the host and stay. `suspend` and `resume` continue the conversation; after `stop` it [begins anew](https://googlecloudplatform.github.io/scion/local/agent-lifecycle/). Agents going on by themselves after a reboot: not found | documentation |
| **Workstation or hosted** | The same program. **Workstation**: on loopback, a one-time link as sign-in, the host's own CLI logins given to agents. **[Hosted on one node](https://googlecloudplatform.github.io/scion/hosted/single-node/overview/)**: reachable, sign-in by Google, GitHub or OIDC, nothing taken from the host, SQLite. The mode without a server is [removed](https://googlecloudplatform.github.io/scion/reference/local-mode-removal/) | documentation |
| **Install, update** | One program and the images. `scion update`, or a button in the admin pages, which can also do it by itself at night. Going back is [refused below a floor](https://googlecloudplatform.github.io/scion/release-notes/v0-6-0-preview-1/) that rises with the database | documentation |

<a id="security"></a>
## Its wall against ours

| | Scion | Ours | |
|---|---|---|---|
| **Wall** | The container runtime. With Docker by default only one capability less, `sudo` inside; a [hardened mode](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/runtime/common.go#L1224) since `v0.6.0-preview.1`, off by default | The same kind of wall, a shared kernel. With Docker inside, Sysbox maps root to nobody | **Ours stronger** with Docker; else alike, theirs stronger if hardened |
| **The host's network** | **With Docker and a Hub on loopback the agent runs with [`--network=host`](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/runtime/common.go#L2557)**: it reaches whatever listens on the machine's loopback. Not with Podman, which it [prefers on Linux where it is installed](https://googlecloudplatform.github.io/scion/contributing/architecture/#runtime), nor with a Hub at an address of its own. Isolation is an [open item](https://github.com/ptone/scion/issues/3560) | No container of an agent is on the host's network (rule 46) | **Ours stronger** |
| **Other agents** | Docker's default network where no other is named ([source](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/runtime/common.go#L623)): they reach each other's ports (**inference**, from how Docker does it) | No run reaches another's ports (NET-05) | **Ours stronger** |
| **Claude's login** | [In the container](https://googlecloudplatform.github.io/scion/local/agent-credentials/), as a file or as the token of `claude setup-token` | In no container that runs Claude Code: the credential proxy adds it (SEC-09, SEC-23) | **Ours stronger** |
| **GitHub** | The App's key at the Hub; in the container a token of an hour for one repository, renewed. **[One set of permissions for a project](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/store/models.go#L5428)** | The same, but **by role**, and another App for the reviewer | **Ours finer** |
| **Other secrets** | Kept at the Hub, encrypted; by project, user or single agent; some fetched on demand. Given to the agent as they are, long-lived ones too | No long-lived one enters, an AnyConnect cookie apart (SEC-10) | **Ours stronger**; theirs has more choice |
| **Who may start what** | `full` may start agents, never with more than it has. **But `full` is the [default](https://googlecloudplatform.github.io/scion/hosted/ha/permissions/#creation-time-role-ceilings), and also reads the project's secrets and writes templates.** A narrower right is an [open item](https://github.com/ptone/scion/issues/7540) | Only a role that `orchestrates`, only the roles named, up to `maxSessions` | **Ours stronger** |
| **Steering** | Within its project `full` may [delete any agent](https://googlecloudplatform.github.io/scion/hosted/ha/permissions/); who may message whom has six settings | The lead its own sessions alone | Ours narrower; their message settings are finer |
| **Way out** | An [optional firewall](https://googlecloudplatform.github.io/scion/reference/server-config/) by a list of names, resolved at the start ([its gaps](https://github.com/GoogleCloudPlatform/scion/issues/4955)) | Open | **Theirs stronger**, if switched on |
| **Sign-in, people** | Always one, also on loopback; users, groups, rights, a record of who did what | None on loopback, Google's in front with `--sign-in`; one user | **Theirs stronger** |
| **The program on the host** | Runs as a user in the [`docker` group](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/scripts/single-node-vm/cloud-init.yaml#L44), which its own script calls [as good as root](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/scripts/single-node-vm/scion-layout.sh#L137) | The user is not in that group (SEC-17); a small broker of root's takes typed requests | **Ours stronger** |

Published advisories: none by GitHub's API. That may mean that none was looked for: reports go to Google's intake, and the project is [outside Google's reward programme](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/README.md#L175).

<a id="granularity"></a>
## Rights, roles and orchestration, item by item

What counts most for the user ([answer 1](08-users-answers.md)). **●** enforced, **◐** in part or coarser, **○** only told or not there.

| What ours enforces | Scion | Why |
|---|---|---|
| Rights at GitHub by role | **○** | The token is [made from the project](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/github_app_mint.go#L79); nothing of agent or template goes into it. Its [design](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/.design/github-app.md) once had `github_permissions` in a template; in the code it was not found |
| The reviewer is somebody else than the coder | **○** | One App for the whole Hub; an App for each agent was [rejected in the design](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/.design/github-app.md). GitHub lets [nobody approve their own pull request](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/approving-a-pull-request-with-required-reviews) |
| Merge only what is approved and green, into the integration branch | **○** | Not found: no call of GitHub's merge in the source. GitHub's own branch rules remain |
| Which roles a lead may start | **○** | Proposed, not built: an [exploratory design of 2026-02-11](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/.design/multi-agent-explore.md#L58) gives a template `allowed_templates`, "what this role can spawn"; in the code neither that nor the next row's field was found. A lead may pick any template and write new ones |
| Cap on a lead's sessions | **◐** | [By project](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/seed.go#L2387), unlimited as shipped, and [by machine](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/seed.go#L2391), 100. Not by lead: `max_sub_agents` is in the same design alone |
| CI delivered to a session | **◐** | `github.ci_completed`: the agent [subscribes itself](https://googlecloudplatform.github.io/scion/hosted/user/github-triggers/). Experiment, off. **Needs an address GitHub can reach**; we poll and need none (SEC-96) |
| Reviews delivered to a session | **○** for reviews by agents | Events that [its own App caused are dropped on arrival](https://googlecloudplatform.github.io/scion/hosted/user/github-triggers/#own-app-bot-loop-guard). A person's review arrives |
| A session's branch, base, target | **◐** | Branch yes; base and target not found |
| Model and effort by role | **●** | `model` and `thinking_level` in the template, and anew at each start |
| Plugins, MCP servers by role | **●** | `mcp_servers`, `skills` in the template |
| Read on, wait, interrupt, stop, resume, delete | **●** | Commands, and news of a child unasked |

**Could rights by role be had by a trick?** Two were looked at, both **inference**:

- **A project for each role** on the same repository, each with its own permissions: the Hub allows it. But an agent starts others [in its own project alone](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/handlers_agent_create_helpers.go#L2963), so no lead could start the others, and the reviewer is still the same App.
- **A token of ours as the agent's own secret.** It wins for `gh`, but `git` [goes on with the project's App](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/github_token_delivery.go#L640). So the project must have no App, and with it go Scion's tokens and events. Then something of ours makes the tokens, renews them each hour and starts the agents: our `token-auth` and our orchestrator again.

<a id="map"></a>
## Our parts and theirs

Lines are ours at `fa0e4318`, **every row counted the same way**: all lines, blank ones and comments too, of the code files under `web/`, `src/`, `drivers/`, `plugins/` and `agents/` (`.py`, `.sh`, `.ts`, `.tsx`, `.mjs`, `.css`, `.html`, and programs without an ending). Not counted: tests, every `spec/` folder with its models, Markdown, JSON with the lock file and the manifests, and what lies elsewhere (the installers, the Dockerfile, `.github/`, `examples/`). Together 53,462; each row is rounded.

| Ours | Lines | Scion has |
|---|---|---|
| `web`, `drivers/web`, `drivers/cli` | 12,200 | **The same and more**: chat, terminals, phones. List of the changed files with diffs: not found |
| Sandbox service, `src/orchestration` | 8,300 | **The same** |
| Docker broker | 3,300 | Nothing like it: its user is in the `docker` group |
| `agents/`, agent service | 3,100 | **The same**, ten CLIs, DeepSeek by way of [`pi`](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/harnesses/pi/config.yaml); one of one's own can be added |
| Credential proxy | 1,250 | **Nothing with Docker.** Only on [Substrate, on Google's Kubernetes](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/deploy/substrate/README.md), for API keys |
| `token-auth`, credentials service, `github` | 2,700 | **In part**: one App, rights by project. No pull requests, issues or **Resolve** in the UI found |
| Orchestrator: plugin, driver, delegation service | 1,600 | **In part**: starting and steering yes; allowed roles, a lead's cap, integration branch, merge tool no |
| Polling service, a role's `triggers` | 970 | **In part**: by webhook, without its own App's events |
| `git-workspace` | 880 | **The same**, without the guard on branches and paths |
| `virtualization` | 160 | **Nothing**: no Docker for the agent. [Under way](#plans) for Sysbox and gVisor, not in the code |
| `vpn` | 870 | **Nothing** |
| `gcp-vm` | 1,490 | Google identities for agents yes, a VM of the project's not found |
| `dev-server`, `vs-code` | 820 | Ports through the Hub with a sign-in: **the same**. VS Code only from a desktop, `scion vscode` |
| `mermaid`, `permissions`, `project-setup`, `data-mounts`, `ca-certs`, `agent-status`, `upstream-proxy` | 1,000 | In part: scripts before the start, shared folders, images of one's own |
| `src/interfaces` and the service interface: what joins the parts above | 13,900 | Its own inside; none of ours would fit it |
| Plugin data service, `src/storage`, `src/common` | 1,000 | Its database |

**What it has and we have not:** several machines, Kubernetes; several users with rights; Telegram, Slack, Discord, Teams; schedules and events from Jira or any webhook; **budgets for tokens by week** (an experiment); documents for review; skills with versions; moving an agent to a new version of its role (`reincarnate`); tracing.

## Could it make our code simpler?

All sizes are **estimates, confidence low**.

| | Goes | We would write | It costs |
|---|---|---|---|
| **a. Scion whole, our pieces from outside** | **29,000 to 36,000 of 53,000 lines**, [added up below](#sum) | 3,000 to 6,000: the orchestrator's rules over its API, tokens by role with their renewal, polling for events, the merge tool, images | **Docker inside, Claude's login outside, NetBird and AnyConnect**, the small root broker. Updates of a program that changes daily |
| **b. Single parts** | Nothing | – | Its parts are Go and hang on the Hub and its database; none was found that is made to be used alone |
| **c. Not at all** | Nothing | Nothing | Nothing |

<a id="sum"></a>
**How the lines of a. add up.** Wholly gone: web UI and command line 12,200, sandbox service and `src/orchestration` 8,300, Docker broker 3,300, `agents/` and agent service 3,100, `git-workspace` 900, `dev-server` and `vs-code` 800: **28,600**. Of the interfaces' 13,900 nothing at the lower end, half (7,000) at the upper: what stays (tokens, polling, orchestrator) is built on them. The share is a guess, the rest is counted.

**How a. would be built** (**inference**). The lead gets the role `baseline`, which cannot start agents, and an MCP server of ours from its template. Our service holds a user's access token for the Hub, checks role and cap, starts the agents and gives each its GitHub token. That is today's orchestrator with another layer below it.
Extension points it has: templates, harness-configs, scripts before the start, the REST API, webhooks as triggers, MCP servers. **Plugins are for message services alone**, and its [own MCP server](https://googlecloudplatform.github.io/scion/hosted/user/mcp-server/) reads and sends messages but starts nobody. What is missing in the wall cannot be added from outside: it takes a change in Scion.

So **a. takes away what works and leaves us what is hard.** The user's concern, roles and orchestration at our fineness, would be written once more, not saved.

## What one would depend on

| | |
|---|---|
| **Support** | "[Not an officially supported Google product](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/README.md#L175)"; "evolving rapidly", "APIs and configuration may change between releases" ([README](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/README.md#L96)) |
| **People** | 10,067 of its 10,727 commits are by one author (GitHub's and git's count) |
| **Pace** | About 2,000 commits in December. 417 since the commit tagged `v0.5.0`, of 24 December, 233 of them since that version was published on 28 December. Security fixes go to the newest release of a channel alone ([policy](https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/.github/SECURITY.md)) |
| **Size** | 1.9 million lines of Go without tests and the generated database code, 0.5 million of TypeScript. Nobody here could mend it |
| **Experiments** | Triggers, GitHub events, budgets, Docker Sandboxes: all alpha and off as shipped |
| **Issues** | 51 open in Google's repository; the planning is in the author's fork, with [a public roadmap](https://github.com/orgs/scion-frontiers/projects/5/views/2) of 476 items |

<a id="plans"></a>
**What its plans say on our three points:**

- **Login outside the agent:** [a credential proxy](https://github.com/ptone/scion/issues/493) is accepted, "nothing like it exists on main", "needs a design spike". On the roadmap as *Todo*.
- **Docker inside: under way, not in the code.** In a contributor's fork an [open proposal](https://github.com/miller79/scion/issues/37) has the main author's word of 2026-11-21 for a first step: a runtime that the operator sets for Docker and Podman, which "unlocks Sysbox (`sysbox-runc`), gVisor (`runsc`), and Kata". Sysbox is what we use. The contributor's prototype goes on in [their fork](https://github.com/miller79/scion/pull/261), in place of [an earlier one](https://github.com/miller79/scion/pull/249). On Kubernetes, which they prefer, they report Docker working beside agents of an unmodified `v0.6.0-preview.1`, under gVisor.
  A copy of the prototype in Google's repository ([5773](https://github.com/GoogleCloudPlatform/scion/issues/5773)) had only been opened in the wrong place. The Docker Sandboxes runtime [refuses Docker on purpose](https://googlecloudplatform.github.io/scion/local/docker-sandbox/).
- **Rights at GitHub by role:** no item found, in either repository or on the roadmap. A search that finds nothing is no proof.

<a id="corrections"></a>
## What this corrects in the survey

| The survey said | Closer reading |
|---|---|
| The one that would take "roles, orchestration and UI off us together" | **The UI yes, roles and orchestration not at our fineness.** Its mark for roles and steering goes from ● to ◐ |
| "No Docker Engine in its images" | Right, and the page it came from is about **an experimental runtime on Docker Sandboxes**, which the survey did not name |
| GitHub App tokens by project, not by role | Confirmed in the source |
| Claude's login goes in | Confirmed. On a workstation even the host's own login file, by itself |
| Verdict "watch, for Docker inside or rights by role" | Kept, with sharper conditions below |

<a id="sbx"></a>
## Of use now: what its authors learned about Docker Sandboxes

Scion's contributor tried `sbx` v0.55.0 on a Mac and wrote down where it differs from Docker ([issue](https://github.com/GoogleCloudPlatform/scion/issues/6699), [documentation](https://googlecloudplatform.github.io/scion/local/docker-sandbox/)). That is a report, on another system than ours, and bears on **ASM-113 and ASM-114**:

1. **A read-only folder inside a writable one is read-only only inside the VM**: root there can take the mount away and write to the host. Docker inside means root. So nothing read-only of ours may lie inside `/workspace`. A folder mounted by itself is held by the host.
2. `sbx` mounts folders only, no single files, and the first one always writable at its own path of the host.
3. **It does not run an image's entry point**; what should run has to be started by `sbx exec`. Without `sbx run -d` the sandbox stops about 30 s after the last command.
4. **Docker's engine comes with `sbx`'s own kits, not with an image of one's own.** ASM-114 should say which image it uses.
5. It pulls images from a registry, not from the host's Docker. It has no labels, so the caller keeps its own list.
6. 0.3 to 0.5 GB of memory for each sandbox besides the agent's.

<a id="again"></a>
## Recommendation

**Leave it: no PoC, no adoption, no part taken over.** Confidence high for today, since each missing piece was looked for in the source.

*Trade-off:* we go on keeping up a web UI and a session service that Scion has in a richer form, and that its author improves daily. That is the larger part of our code.

**Look again when all three are there**, in a stable release and with plain Docker or Docker Sandboxes: rights at GitHub for each template or agent, with a reviewer who can approve; [the credential proxy](https://github.com/ptone/scion/issues/493); Docker for the agent, [the one nearest to coming](#plans). A glance at the release notes every few months is enough.

**Its place among the steps** of the [index](../index.md#recommendation) and of [microvm](../../microvm/options.md): none of them changes. Docker Sandboxes (ASM-113, ASM-114) stays the first thing to try, for it takes the wall off us and leaves roles and orchestrator whole. That is the opposite of Scion, and nearer to what the user wants. Its PoC should know the six points above.

**Open:** whether the end of CI reaches an agent whose commit was pushed by Scion's own App, since events of that App are dropped (not settled by reading); how several agents get on with one Claude login file that is renewed; whether its web UI shows diffs. None would change the recommendation.

**Confidence:** high on rights, token, network mode, login and limits (source); medium on life cycle, updates and the table of parts (documentation, much of it skimmed); low on all sizes.
