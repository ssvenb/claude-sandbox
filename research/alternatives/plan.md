**Feasibility:** no assumptions

# Plan: the whole market, from managed products to single parts

Written 2027-01-01, before the research, on `claude-code/20270101-f4c2f8` at `37e8cca0`.

**Question.** Which projects and products of today could replace claude-sandbox, wholly or in part, and what would each cost a month?

**Decision it serves.** Whether to keep developing our own, move to a product, rebuild on a foundation, or swap single parts, and which few candidates to look at next. Adopting OpenShell is undecided and stays so here.
"Nothing fits, keep ours" is as good a result as "adopt X".

**Why a topic of its own.** [existing-projects](../existing-projects/index.md) asks which project could replace our isolation, credentials and access control, and left hosted services out on purpose. This one asks about the whole product, hosted ones included, with a criterion
that one has not: the price. What is written there is linked, not repeated; what is out of date there is corrected there.

## What a candidate is held against

| | Ours today | Source |
|---|---|---|
| 1 | A choice of agent: Claude Code, Copilot CLI, DeepSeek, with the user's **subscriptions** | `agents/` |
| 2 | Several sessions side by side, each with a role (briefing, model, effort, rights); one session starts and steers others | `plugins/orchestrator`, README |
| 3 | A web UI: chats, changes, demo of the project, VS Code | `drivers/web` |
| 4 | No long-lived key in the agent's container; short-lived GitHub App and Google tokens for each role | SEC-09, SEC-10 |
| 5 | Private networks: NetBird, AnyConnect | `plugins/vpn` |
| 6 | Docker for the agent, open internet | [answers 1 and 3](../existing-projects/findings/10-users-answers.md#the-answers) |
| 7 | One machine, one user, code and conversations on it | existing-projects' [plan](../existing-projects/plan.md) |

**Criteria**, in this order: (1) how many of the seven it covers, and which it cannot; (2) where code and credentials go; (3) the price of a month, inference included; (4) licence, maturity, dependence on one vendor; (5) what we would still have to write.
For a hosted product 7 is a loss to be named, not a reason to leave it out: the user asked for them.

## The usage profile

Assumed by us, not told by the user. One user. A **session-hour** is one agent session at work for an hour.

| | Light | Heavy |
|---|---|---|
| Sessions side by side | 2 | 6 |
| Hours a day · days a month | 4 · 20 | 10 · 26 |
| Session-hours a month | 160 | 1,560 |
| Sandbox | 2 vCPU, 8 GB, 20 GB disk | 4 vCPU, 16 GB, 40 GB disk |

Backed by this repository: 715 commits and 66 pull requests from 2026-12-25 to 2027-01-01 (git and GitHub, 2027-01-01), each pull request by a coding and a reviewing session: nearer to heavy. The tokens of a session-hour are set in the page on costs, from a published figure and a measurement.

## Method

Four tiers: managed products, self-hosted wholes, foundations, parts. For each: search wide, then read the vendor's or the project's own pages; prices from the vendor's pricing page alone, with the date. A page that cannot be read is named as such, never filled in from memory.
GitHub's API for licence, last release, recent commits and open issues. Agents of ours collect by tier; each price and each fact a recommendation rests on is read again against its source before it is written here. Nothing is run.
Only recommended candidates get assumptions.

<a id="follow-up-claude-codes-cloud"></a>
## Follow-up: Claude Code's cloud in depth

Written 2027-01-01, before the research, on `claude-code/20270101-fe9747` at `1afcdaf0`.

**The user's question.** "And what does Claude Code, cloud lack compared to our project? Is it extensible? Maybe we could host MCP servers on our server which we give Claude Code cloud access to? How could I implement the roles and an orchestrator?"

**Decision it serves.** Whether the one managed candidate that costs nothing more is worth a trial or a build, and which. Nothing is decided; "it cannot be made to fit" is as good a result.

**What is asked of each way to build it**, in this order:

1. Are a role's rights **enforced**, by something the session does not control, or only told to it?
2. Can a lead start, read, message, wait for and end sessions, with a cap?
3. Do CI results and reviews reach a session by themselves?
4. Does the user's subscription carry it, and do Anthropic's terms allow it?
5. How much is left for us to write and to run?

**Constraints.** The security model stays the measure: what the session has, the agent has (SEC-02), and no long-lived key goes into it (SEC-09). One user on an individual plan (Pro, Max or Ultra), not a Team or Enterprise, unless a page says what that would add.

**Method.** This repository's README, specs, plugins, drivers and example roles for our side. For theirs Anthropic's documentation alone, fetched in full on the day in its `.md` form from the two `llms.txt`, searched for each extension point and for each "not in cloud sessions". Where it is silent: "not found". Nothing is run; what needs proof gets an assumption that names who can test it.

**After the user's [answers](findings/08-users-answers.md)** (2027-01-01) the criteria are weighed anew: how finely rights, roles and orchestration can be set comes first; data at a vendor, closed source, the VPNs and the other agents no longer rule anything out. The heavy profile is the user's.

<a id="follow-up-scion"></a>
## Follow-up: Google's Scion in depth

Written 2027-01-01, before the research, on `claude-code/20270101-73b604` at `fa0e4318`.

**The user's question.** "How does Scion work?"

**Decision it serves.** Whether Scion could make our code simpler: taken whole, in parts, as a source of ideas, or not at all. Nothing is decided; "leave it" is as good a result.

**Criteria**, in the order of the [user's answers](findings/08-users-answers.md): (1) how finely rights, roles and orchestration can be set: rights at GitHub by role, which roles a lead may start, a cap, CI and reviews delivered to sessions, a session's branch, base and target, model and effort by role; (2) where credentials lie and what an agent reaches; (3) what of ours would go, what we would write; (4) pace, support, who stands behind it. VPNs and the other agents are wishes.

**Method.** Scion's source, documentation, changelog and issues at one commit of the day, read, never run; where documentation and source differ, the source counts and the difference is named. Ours from the README, `spec/` and the components' folders. Where nothing is found: "not found". Assumptions only if a PoC is recommended.

<a id="follow-up-agentgateway"></a>
## Follow-up: agentgateway as the one policy point

Written 2027-01-01 together with [page 10](findings/10-agentgateway-policy-point.md), after the PoC of pull request #618, whose experiments had their criteria from its task beforehand.

**The user's question** is at the head of that page. **Decision it serves:** whether the design with containers on three levels is to be taken further, and with agentgateway or OpenShell as its policy point. Nothing is decided.

**Criteria:** the user's [decision 7](../existing-projects/findings/15-levels.md#the-decisions) (all access through one point, no tokens and no Docker networks of ours for it); what is shown by an experiment and what only read; what stays ours. **Method:** the READMEs, logs and reviews of lab/077 to 086 against existing-projects' pages 15 to 18. No new sources, nothing run.

<a id="follow-up-central-gateway"></a>
## Follow-up: everything through agentgateway, on the trusted side too

Written 2027-01-02, before the research, on `claude-code/20270102-197281` at `e052d4ce`.

**The user's question.** "Also evaluate this approach. Is this a common pattern? What problems might arise with it?" **The approach**, which the user decided that day to try: "The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code." Every container but the web edge gets a Docker network of its own with agentgateway as the only other member, nothing passes between two but by a rule, and the services' own key handshake is replaced.

**Decision it serves.** Not whether to try it, which is decided, but whether and how to adopt it afterwards: what has to hold, what is kept as a second line, what is the user's to say. "Sound only with changes" is as good a result as "sound" or "not sound". A second PoC runs beside this research; its experiments are neither waited for nor repeated.

**Constraints.** One user, one machine, tens of containers; not given to others for now; KEEP IT SIMPLE; the granularity of rights, roles and orchestration comes first ([answers](findings/08-users-answers.md)). The agent is hostile (SEC-02, SEC-08); a run outlives a restart of every service (SVC-38).

**Criteria**, in this order: (1) what an untrusted session gains when one part fails: a wrong rule, a bug of the gateway, a service taken over; (2) whether that failure is seen; (3) rights as fine as today's; (4) whether runs go on; (5) how much is ours to write and keep up, before and after.

**Method.** (a) The names and advice of the established patterns from standards and the projects' own documentation, each read that day. (b) agentgateway's source, documentation, examples, advisories, releases and governance at v1.9.0. (c) Docker's documentation and source for what it promises of isolated networks. (d) Our side from `spec/`, the services' code and lab/025 to 038 and 077 to 086. Each problem gets how likely, how bad and what lessens it, for this machine: **estimates**, marked as such. Where nothing is found: "not found". Nothing is run.

**A further question of the user's**, of the same day: "Is something like a lightweight service mesh out there which is commonly used for docker stacks?" Asked of each candidate: used on plain Docker or only possible, by its own documentation; what it brings (identity not by address, mTLS, rules by service and path); what it needs; its weight for tens of containers. Then held against the three unusual points of the design. Answered on [page 12](findings/12-mesh-for-docker.md).

<a id="follow-up-zero-trust-agents"></a>
## Follow-up: what else enforces zero trust for agents?

Written 2027-01-02, before the research, on `claude-code/20270102-e19eba` at `8ad04265`.

**The user's question.** "Research first if there are any other mechanisms commonly used to enforce some kind of zero trust like architecture in the era of agents."

**Decision it serves.** Whether the mechanism of the [central gateway](findings/11-central-gateway-design.md) is the right one, before the user settles three open points: what proves who calls where one container holds several plugins (the container, a container for each, a token); how a program on the host gets in (unix socket, client certificate, token); one gateway or two. "None settles it better" is as good a result as a new mechanism.

**Constraints.** One user, one machine, plain Docker, tens of containers; containers carry application code only; KEEP IT SIMPLE; the agent is hostile (SEC-02, SEC-08); granularity of rights, roles and orchestration first ([answers](findings/08-users-answers.md)).

**Criteria**, in this order: (1) which job of the design it does: who calls, what they may do, keys kept from the agent, agents kept apart, telling plugins in one container apart, the way in from the host; (2) code or secrets in the containers; (3) what it needs besides; (4) its weight here; (5) how common it is, by shipped products and documented use. Announcements and drafts are named as such.

**Method.** Six families (identity; credentials; policy outside the agent; below the proxy; at the resource; published architectures), each from standards, drafts at the IETF's tracker, product documentation and repositories, read that day. Search finds candidates; only what was opened is cited. Pages 04, 10, 11 and 12 are gone on from, not repeated. Where nothing is found: "not found". Nothing is run.

<a id="follow-up-central-gateway-poc"></a>
## Follow-up: the second PoC, all security at the gateway

Written 2027-01-02, before the page, on `claude-code/20270102-aeadcd` at `c3403253`, after the PoC of pull request #621, whose criteria came from its own task.

**The question.** Can agentgateway carry all security mechanisms, so that the containers hold application code alone? It is the user's design decision of 2027-01-02, put as a question.

**Decision it serves.** Whether and how to adopt the design. Nothing is decided by the page, neither the design nor any of its open points.

**Criteria.** For each experiment: its verdict and the limits that its README names, never wider; what stays ours; what would go and what would have to be written; what is not tested. Where the PoC and pages 11 and 13 recommend different things on one point, both stand side by side with the danger each one answers.

**Method.** The READMEs, scripts, logs and reviews of lab/087 to 095 and the shared stand, against ASM-129 to ASM-137 and pages 10, 11 and 13. No new sources, nothing run. A status changes only where an experiment's verdict names the assumption.
