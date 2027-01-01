**Feasibility:** no assumptions

# Tier 2: self-hosted projects, and orchestrators and web UIs

Read 2027-01-01: repositories, their documentation, GitHub's API. Commits are since 2026-12-01; advisories are the published ones. Sources: the links and [sources.md](../sources.md).

**Could one replace the whole? No.** The nearest is Google's Scion. **Two things none of them has:** a VPN for the agent (Tailscale in Netclode aside), and Claude's subscription login kept outside the agent's container as a matter of course. Both are ours today.

## Wholes

| | Agents, subscriptions | Roles · one session steers others | Web UI | Keys outside | Docker inside | One machine | Licence, state | Verdict |
|---|---|---|---|---|---|---|---|---|
| **[Scion](https://github.com/GoogleCloudPlatform/scion)** (Google) | [Claude Code, Codex, Copilot](https://googlecloudplatform.github.io/scion/supported-harnesses/) · yes | [Templates](https://googlecloudplatform.github.io/scion/local/templates/), without rights of their own at GitHub · [yes](https://googlecloudplatform.github.io/scion/reference/security/), any role, a cap by project | Yes; VS Code only from a desktop | GitHub App tokens of an hour, [by project, not by role](https://googlecloudplatform.github.io/scion/hosted/single-node/github-app/). **[Claude's login goes in](https://googlecloudplatform.github.io/scion/local/agent-credentials/)** | [No Docker Engine in its images](https://googlecloudplatform.github.io/scion/local/docker-sandbox/), nor in its experimental runtime on Docker Sandboxes | Yes | Apache-2.0 · v0.5.0, 2026-12-28 · 2,105 commits, nearly all by one author · "evolving rapidly" | **Closest in shape.** Leave it, look again on [three conditions](09-scion.md#again) |
| [OpenHands Agent Canvas](https://github.com/OpenHands/OpenHands) | [Claude Code, Codex and others](https://docs.openhands.dev/openhands/usage/agent-canvas/acp-agents.md) · yes | Profiles · not found | Yes, with VS Code | **No** | [Only `--privileged`](https://docs.openhands.dev/openhands/usage/agent-canvas/backend-setup/docker.md) | Yes | MIT; Enterprise is a 30-day trial licence · v1.60.1, 2027-01-01 · two high [advisories](https://github.com/OpenHands/software-agent-sdk/security/advisories) of 2026-11-13: a way round its Docker sandbox | Weaker wall than ours |
| [Coder](https://github.com/coder/coder) | Its own by API key; Claude Code inside a workspace | In part · its own agent only | Yes | **Yes for its own agent**, no for Claude Code on a plan | Yes, Sysbox too | Yes | AGPL-3.0, parts Premium · 63 advisories. Its Tasks are removed, [AgentAPI](https://github.com/coder/agentapi) is archived | For teams; a platform beside ours, as [before](../../existing-projects/findings/03-others.md) |
| [CoCoon](https://github.com/adziendziolD/cocoon) | Claude Code, Codex and others · yes | In part · yes, by MCP | Yes | Keys by placeholder; Claude's plan token "experimental and off by default"; GitHub's token not | Not found | Yes | MIT · no release, 31 stars, one author | Right idea, too young |
| [Open-Inspect](https://github.com/open-inspect/background-agents) | OpenCode, Claude · yes | In part · yes | Yes, with VS Code | In part; "repository code can read the token" | With one provider | **No**: sandboxes only at a provider | MIT · 135 commits | No |
| [GitSeed](https://github.com/gitseed-dev/gitseed) | Claude Code, Codex · yes | Five fixed stages | Yes | **Git: yes, a separate container pushes.** Claude's login is readable | Not found | Yes | Apache-2.0 · one author, 50 stars | Worth reading for its push step |
| [Omnigent](https://github.com/omnigent-ai/omnigent) | Claude Code, Codex, Copilot · yes | Yes · yes | Yes | In part | Not established | Yes | Apache-2.0, "alpha" · **4 critical, 9 high advisories** | No |
| [Moyai](https://github.com/BerriAI/moyai) | Claude Code, Codex, Copilot | Yes · yes | Yes | Yes | Not read | **No**, needs Kubernetes | MIT | No |
| [Netclode](https://github.com/angristan/netclode) | as [before](../../existing-projects/findings/03-others.md) | No | No, an iOS app | Yes | Yes | k3s | **Still no licence**; no commit on its default branch since 2026-08-08 | No |
| [Trinity](https://github.com/Abilityai/trinity), [Omnara](https://github.com/omnara-ai/omnara) | company agents; its own agent by API key | | | | | | Apache-2.0 | Other aims |

**What they cost.** All free to host oneself. OpenHands Teams, self-hosted, is ["$500/month" for 10 users](https://www.openhands.dev/pricing). Coder Community allows [5 active agents](https://coder.com/pricing), one fewer than our heavy profile; Premium's page shows no figure. Models come by one's own key or plan, so the inference is [as today](05-costs.md).

**Smaller, by listing and README:** [coi](https://github.com/coipond/coi) (Incus containers with Docker, a command line) · [Dockside](https://github.com/newsnowlabs/dockside) (Sysbox, a browser IDE, no agents' orchestration) · [Kelos](https://github.com/kelos-dev/kelos) (Kubernetes) · [Agentrove](https://github.com/Mng-dev-ai/agentrove) (a lead chat starts workers, in worktrees) ·
[Cloudroom](https://github.com/davidondrej/cloudroom) and [Paradev](https://github.com/ParadevAI/Paradev) ([page 01](01-managed.md#of-other-vendors)) · [Valet](https://github.com/yourbuddyconner/valet) (stalled) · [Tekton](https://github.com/lambdaclass/tekton) (no licence).

## Orchestrators and web UIs (a part)

They run the agents' own CLIs as the user's processes, in git worktrees. They could replace our `drivers/web` and `plugins/orchestrator` at most; **wall, keys, VPN and Docker stay ours**, and our UI also shows changes, demos, projects and sign-ins that none of them knows.

| | Licence · last release | Advisories | Worth |
|---|---|---|---|
| **[Paseo](https://github.com/getpaseo/paseo)** | Apache-2.0 · v0.23.3, 2027-01-01 | 1 critical, 6 high | Claude Code, Codex, Copilot; agents start and message others; self-hosted web UI in Docker, phones. **The strongest of these** |
| [T3 Code](https://github.com/pingdotgg/t3code) | MIT · v0.1.18, 2026-12-26 | none | Server and web app, existing subscriptions |
| [CloudCLI](https://github.com/siteboon/claudecodeui) | AGPL-3.0 · v1.37.15, 2026-12-27 | 3 critical | Chat, files, git, terminal |
| [Orca](https://github.com/stablyai/orca) | MIT · v1.4.329, 2026-12-31 | none | One agent starts workers |
| [OpenCode](https://github.com/anomalyco/opencode) | MIT · v2.7.0, 2026-12-29 | 1 critical, 3 high | Its own agent with a web UI |
| [Happy](https://github.com/slopus/happy) | MIT · 2026-09-22 | none | Encrypted remote for phone and web |
| [Multica](https://github.com/multica-ai/multica) | Apache-2.0 with conditions · v0.19.2 | none | Boards, a lead agent; ["does not sandbox"](https://multica.ai/docs/security-model) |
| [Paperclip](https://github.com/paperclipai/paperclip) | MIT · v2026.1221.0 | 5 critical, 4 high | Companies of agents |
| [Emdash](https://github.com/generalaction/emdash), [Nimbalyst](https://github.com/nimbalyst/nimbalyst), [Sculptor](https://github.com/imbue-ai/sculptor), [Claude Squad](https://github.com/smtg-ai/claude-squad) | Apache-2.0, MIT, MIT, AGPL-3.0 | 3 high, none, none, none | Desktop or terminal tools |
| [Sandcastle](https://github.com/mattpocock/sandcastle), [Sandbox Agent](https://github.com/rivet-dev/agents) | MIT, Apache-2.0 | none | Libraries: agents in Docker; one HTTP API over several agents |
| [kagent](https://github.com/kagent-dev/kagent), [AgentField](https://github.com/Agent-Field/agentfield), [Gas Town](https://github.com/gastownhall/gastown) (now Gas City) | Apache-2.0, Apache-2.0, MIT | none, 5 high, none | Frameworks, not for coding sessions or not for one's own UI |
| [Vibe Kanban](https://github.com/BloopAI/vibe-kanban), [container-use](https://github.com/dagger/container-use), [Cline Kanban](https://github.com/cline/kanban) | | | [Ending](https://vibekanban.com/blog/shutdown), archived, still |

**Recommendation:** none for a PoC. A swap of the UI changes what works best of ours and takes none of the wall off us. Scion was [read in depth](09-scion.md) afterwards: it would take the UI off us, **but not roles and orchestration as finely as ours**, as this page first said ([what was corrected](09-scion.md#corrections)).

**Confidence:** high on licences, dates and advisories; medium on the wholes' columns (documentation, in part code); low on the second table beyond licence and date (README alone).
