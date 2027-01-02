**Feasibility:** open

# What else enforces zero trust for agents?

Written 2027-01-02, all sources read that day; [list](../sources.md#zero-trust-agents) · [plan](../plan.md#follow-up-zero-trust-agents). It goes on from [page 11](11-central-gateway-design.md) (the user's design) and [page 12](12-mesh-for-docker.md) (meshes). Nothing was run, nothing is decided.

**The user's question:** "Research first if there are any other mechanisms commonly used to enforce some kind of zero trust like architecture in the era of agents."

Marks: **[F]** read in the source linked; **[I]** our inference; **[E]** estimate.

## Answer

**Yes, and they come in two families. Yours belongs to the first.**

1. **Products that run untrusted agents shut them in and let one proxy decide.** The sandbox has no way out but to an enforcing proxy outside it, which also adds the keys. Anthropic, OpenAI's Codex, GitHub, Docker, OpenShell, Cloudflare and Vercel all ship a form of this. It needs no identity inside the sandbox.
2. **Companies with many agents and teams give each agent a cryptographic identity**, and a gateway and the services check it. Google, Microsoft, AWS and Uber do this. It needs an identity provider or a cloud.

**So the mechanism is the right one, and nothing found replaces it at a cost that fits one machine.** One thing differs from the shipped tools nearest to ours, OpenShell on Docker and GitHub's: **they give each sandbox an enforcing proxy of its own**, not one for all.

**Recommendation: stay with the design, and try one gateway for each session** plus one for the trusted side. It is the same image with a small file each. For sessions the question "who calls?" then disappears, as each gateway has one client. To be shown first: that thirty of them are light enough (ASM-137).

**What the guidance is stricter on than page 11 said:** Anthropic's own zero trust guide calls network segmentation "a backstop, not the primary boundary" and wants each service to accept connections "only from the specific callers its policy names". That speaks for keeping the services' lists of callers, and the handshake, on the trusted side.

<a id="mechanisms"></a>
## The mechanisms

"Common" is our judgement [I] from shipped products and documented use.

### Shut in, with a proxy that decides and adds keys · the common form for coding agents

| Who ships it | How the sandbox is cut off | How the proxy knows the sandbox | Keys [F] |
|---|---|---|---|
| **[OpenShell](https://docs.nvidia.com/openshell/latest/about/architecture)** v0.1.15, on Docker | "Workload container has networking turned off"; a unix socket leads to a supervisor | **A supervisor container of its own for each sandbox.** On Kubernetes one may be shared | Placeholders inside, real ones added outside |
| **[GitHub's agent firewall](https://github.com/github/gh-aw-firewall)** v0.30.7, for Agentic Workflows | A Docker network with a Squid proxy | **Three containers for each run**: agent, Squid, a proxy with the model's keys | The model's keys outside |
| **Anthropic's [sandbox-runtime](https://github.com/anthropics/sandbox-runtime)** v0.0.84, in Claude Code | Network namespace removed; unix sockets mounted in, bridged by `socat` | The socket | Proxy can add them |
| **Anthropic's [deployment guide](https://code.claude.com/docs/en/agent-sdk/secure-deployment)** | `docker run --network none` and a mounted socket | The socket | "The recommended approach is to run a proxy outside the agent's security boundary that injects credentials" |
| **[Codex](https://github.com/openai/codex/blob/main/codex-rs/linux-sandbox/README.md)** on Linux | Own network namespace, a "TCP->UDS->TCP routing bridge" to the proxy | The bridge | Codex's cloud [removes secrets](https://learn.chatgpt.com/docs/environments/cloud-environment) before the agent starts |
| **[Docker Sandboxes](https://docs.docker.com/sandboxes/security/isolation/)** | A microVM with a network of its own | Not found in its pages | Added by the proxy on the host |
| **[Cloudflare](https://developers.cloudflare.com/sandbox/sdk/guides/outbound-traffic/)**, **[Vercel](https://vercel.com/docs/sandbox/concepts/firewall)** | The platform's network | Cloudflare hands the proxy's code a `containerId`; Vercel: not looked for | Added outside. [E2B](https://docs.e2b.dev/network/internet-access), [Daytona](https://www.daytona.io/docs/en/secrets/), [Modal](https://modal.com/docs/guide/sandbox-networking) document the same |

**What they share** [I, high]: whoever starts the sandbox decides how it is known, and nothing inside proves it. That is the design's idea too. **What they do not share with it:** an IP address as the name, looked up by a proxy that many sandboxes use. None was found that documents this.

### Identity for agents · common in clouds and large companies, not on one machine

| Mechanism | State [F] | Needs |
|---|---|---|
| **[Google's Agent Identity](https://docs.cloud.google.com/iam/docs/agent-identity-overview)** with [Agent Gateway](https://docs.cloud.google.com/gemini/platform/govern/gateways/agent-gateway-overview) | Shipped, parts in preview. A SPIFFE name and a certificate for each agent; the gateway enforces, closed by default | Google's cloud |
| **[Microsoft Entra Agent ID](https://learn.microsoft.com/en-us/entra/agent-id/what-is-microsoft-entra-agent-id)** | Shipped, for all Entra customers; more control needs further licences | Entra |
| **[AWS AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-inbound-auth.html)** | Shipped. Its gateway takes a JWT or an AWS identity | AWS |
| **[Uber](https://www.uber.com/us/en/blog/solving-the-agent-identity-crisis/)**: SPIRE for the machine, a token service for the agent, an MCP gateway that checks | In use by "thousands of internal agents". The best documented case found | SPIRE, a token service, a registry |
| **SPIFFE/SPIRE** v1.17.0 | In production at Uber. On Docker its agent wants Docker's socket ([page 12](12-mesh-for-docker.md)) | A server and an agent |
| **OAuth between agents** | [RFC 8693](https://datatracker.ietf.org/doc/rfc8693/) (token exchange) and [RFC 9449](https://datatracker.ietf.org/doc/rfc9449/) (DPoP, tokens bound to a key) are standards. For agents all are **drafts**: [AIMS](https://datatracker.ietf.org/doc/draft-ietf-wimse-aims/) 01, [transaction tokens](https://datatracker.ietf.org/doc/draft-ietf-oauth-transaction-tokens/) 11, [identity assertion](https://datatracker.ietf.org/doc/draft-ietf-oauth-identity-assertion-authz-grant/) 06 | An authorization server |
| **[MCP's authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)**, version 2026-07-28 | Part of the specification, **optional**, for HTTP alone. Dynamic client registration is deprecated in favour of client ID metadata documents, themselves [a draft](https://datatracker.ietf.org/doc/draft-ietf-oauth-client-id-metadata-document/) | An authorization server |
| **Attestation by hardware** | Anthropic's guide has it in its highest tier alone, "aspirational" for most | TPM or the like |

**How common in truth?** In a [CSA survey](https://cloudsecurityalliance.org/press-releases/2026/03/24/more-than-two-thirds-of-organizations-cannot-clearly-distinguish-ai-agent-from-human-actions) of January 2026 (228 answers, paid for by a vendor of such products) 52% use workload identities for agents, 43% shared service accounts, 31% a person's identity [F]. How many of them use SPIFFE was not found.

### Policy decided outside the agent · common

- **A gateway before the tools.** [AgentCore Policy](https://aws.amazon.com/about-aws/whats-new/2026/03/policy-amazon-bedrock-agentcore-generally-available/), released in March 2026, checks each tool call and its arguments by rules in Cedar, "outside your agent code"; Google's and Uber's gateways do the like [F]. agentgateway does this with CEL ([lab/083](../../../lab/083-gateway-mcp-by-role/README.md)).
- **A separate policy engine** (OPA, Cedar, OpenFGA). All are alive and widely used beyond agents. [AuthZEN](https://openid.net/specs/authorization-api-1_0.html), a final standard since January 2026, is how a gateway asks one, and agentgateway [has an example](https://github.com/agentgateway/agentgateway/tree/v1.9.0/examples/mcp-authzen) [F]. Worth it when several enforcement points share rules. Here CEL from one generator does the same with one part less [I].
- **A person approves single actions.** In every guide, and in Claude Code and Codex. Its known weakness is habit: NIST warns of "consent fatigue", and Anthropic counted [84% fewer prompts](https://www.anthropic.com/research/claude-code-sandboxing) with a sandbox [F]. It goes against autonomous runs, so only for a few grave actions [I].
- **Writes put off.** In [GitHub's workflows](https://github.github.com/gh-aw/introduction/architecture/) the agent only reads; what it wants to write is stored, checked and done by another job [F]. A strong idea, but our agents push and open pull requests as they work.

### Below the proxy · sandbox common, eBPF not

- **Namespaces, seccomp, Landlock, gVisor, microVMs** are the wall in all products above. They keep an agent in; they do not say which op it may call. They stay beside any gateway.
- **Rules by program.** OpenShell tells by `/proc` [which program](https://docs.nvidia.com/openshell/latest/how-it-works/policies/network-rules) asks, and allows hosts for each [F]. It is the one shipped mechanism found that tells programs in one container apart. It needs OpenShell's own process as the parent in the sandbox.
- **eBPF.** [Tetragon](https://tetragon.io/docs/getting-started/install-docker/) v1.8.0 runs on plain Docker, as a **privileged container in the host's process namespace**; its guide for limiting network traffic is for Kubernetes [F]. No product for coding agents was found that enforces with it, only papers and blogs. It sees processes, not requests.

### At the resource · common, and we have it

The API's own limits hold even when the gateway fails. A GitHub App's token can be cut to [chosen repositories and permissions](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app) and ends after an hour [F]; we mint such tokens by role. Federation in place of keys is offered by [OpenAI](https://developers.openai.com/api/docs/guides/workload-identity-federation), which takes SPIFFE, and [Anthropic](https://platform.claude.com/docs/en/manage-claude/workload-identity-federation), for API accounts [F]. **Keep this as the second fence**; for GitHub's GraphQL it is the only one ([page 10](10-agentgateway-policy-point.md)).

### Tokens that can only be narrowed · hardly used for agents

Macaroons are in production at [Fly.io](https://docs.fly.io/security/tokens), for its own API. For agents there is [Tenuo](https://github.com/tenuo-ai/tenuo) v0.3.11 with 118 stars, and its [draft](https://datatracker.ietf.org/doc/draft-niyikiza-oauth-attenuating-agent-tokens/) 02, which the IETF has not adopted [F]. No documented production use for agents was found for macaroons, Biscuit or UCAN. The idea fits a lead that starts workers with fewer rights. Our delegation service already decides that, without tokens in the containers [I].

<a id="guidance"></a>
## What the guidance names as the enforcement point

| Source | State | What it says [F] |
|---|---|---|
| **[NIST's ten tenets](https://www.nist.gov/blogs/cybersecurity-insights/design-tenets-agent-identity-management-systems)** | A blog post of October 2026, to guide demonstrations; no standard | Policy apart from the agent's reasoning, decided without a model; short-lived access; logs outside the agent's reach. And a "cryptographically verifiable" identity for each agent |
| **[Anthropic, Zero Trust for AI Agents](https://claude.com/resources/articles/zero-trust-for-ai-agents)** ([PDF](https://assets.claude.com/4e89a59711a145138bd8edbe7539331abc14ac0b.pdf), p. 14 and 15) | A guide for companies, in three tiers | Cryptographic identity already in the lowest tier. "Identity-based isolation is the primary control"; segmentation is "a backstop". "Enforce isolation at the receiving end" |
| **OWASP**, [Top 10 for agentic applications](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/) and [cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html) | Published | A policy enforcement point before each tool call, a sandbox for each session, limits on the way out. And: "enforce the sender's permissions at the receiving service" |
| **Six agencies (CISA, NSA and others)**, [Careful adoption](https://www.cisa.gov/resources-tools/resources/careful-adoption-agentic-ai-services) | Guidance, updated December 2026. **Its text could not be fetched; by [two](https://www.neo.ai/blog/agentic-ai-security-harness-joint-guidance) [reports](https://securityboulevard.com/2026/12/agent-harness-security-what-the-updated-five-eyes-agentic-ai-guidance-asks-for/)** | Limits enforced by the harness "or surrounding infrastructure, not by model judgement alone"; a central decision point for each request |
| **AIMS**, the IETF's working draft | Draft, informational | "Static API keys are an antipattern for agent identity"; short-lived credentials |

**All agree on** a decision outside the agent, for each action, with short-lived keys. The design does that. **They disagree with it on two points**: the address as identity, and services that check nothing.

*How far that applies* [I, medium]: these texts are for companies with many teams, services and machines. Anthropic's reason is that an attacker who reaches a segment gets through "if the services on the other side accept any caller from that network". A network with a single client leaves less room for that, but a gateway with a wrong rule is just such a caller.

<a id="table"></a>
## Alternative, or beside it?

"Code or secrets" means in the application's containers. Weights for tens of containers on one machine [E].

| Mechanism | Job it would do | Against the design | Code or secrets | Needs besides | Weight here |
|---|---|---|---|---|---|
| **A gateway for each session** | Who calls (sessions); agents kept apart | **Changes it** | None | Nothing new | A container for each session, some 30 MiB |
| **No network, a unix socket** | Who calls; agents kept apart | Alternative to the networks | **A relay in each container** | agentgateway has no listener on a socket, so a relay there too | Light to run, more parts |
| **A unix socket for the host** | Way in from the host | **Beside** | None | One relay before the gateway | Very light |
| **Certificates, our own or by SPIRE** | Who calls | Alternative to the address | **A key in each container** | An authority; SPIRE wants Docker's socket | Medium |
| **OAuth, tokens for each agent** | Who calls, for whom | Alternative | **Both** | An authorization server | Heavy |
| **A cloud's agent identity** | Who calls | No alternative on our machine | Both | That cloud | Does not fit |
| **Proxy that adds keys** | Keys kept from the agent | **Is the design** | None | | |
| **Policy engine** | What a caller may do | Beside, in place of CEL | None | One more service | Light, no gain now |
| **Narrowing tokens** | What a caller may do, handed down | Beside | **Both** | A library, keys | Medium, unproven |
| **OpenShell** | All but roles; programs told apart | Alternative to the whole | Its process in each | Its gateway, a supervisor for each | Medium; [weighed on page 10](10-agentgateway-policy-point.md) |
| **Sandbox or microVM** | Agents kept apart | Beside | None | A microVM needs KVM | We have Sysbox |
| **eBPF (Tetragon)** | Watching; killing a process | Beside | None | Privileged, on the host | Light to run, a large right |
| **The API's own limits** | What a caller may do there | Beside, **have it** | None | | None |

<a id="decisions"></a>
## Against the open decisions and the unusual points

| Question | Does a common mechanism settle it? |
|---|---|
| **What proves who calls, with several plugins in one container?** | **In part: it rules out the token.** The common unit is one identity for each workload. A run's plugins share one process (SEC-29), so a token that one holds all can read. Only OpenShell tells programs apart, and not inside one process. So: **the container alone, and a container of its own for the plugin whose rights must differ.** OWASP's [AISVS 9.3.1](https://github.com/OWASP/AISVS/blob/main/1.0/en/0x10-C09-Orchestration-and-Agentic-Action.md) asks for each tool to be isolated, too |
| **How does a program on the host get in?** | **Yes: a unix socket**, readable by the user alone. Docker itself, sandbox-runtime and OpenShell work so, and [MCP's security advice](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices) names it for local servers. We do it already: the broker hands out the driver's token by the user ID that the kernel reports (SEC-125). No secret is needed. agentgateway v1.9.0 listens on IP addresses only, so a small relay stands before it |
| **One gateway or two?** | **Yes, towards more than one.** On Docker, OpenShell and GitHub run one for each sandbox. Hence a third choice: **one for each session, and one for the trusted side** |
| *Unusual:* **one shared proxy** | **Yes**, by the same. It is also what Istio asks for ([page 11](11-central-gateway-design.md#against)) |
| *Unusual:* **the address as identity** | **For sessions yes**: with a gateway of its own there is no one to tell apart. **For the trusted side no**: what is common there is a certificate or token, a secret in each container, which today's handshake already is. None does it cheaper |
| *Unusual:* **services that check nothing** | **Yes, against it.** Anthropic, OWASP and, where its authorization is used, MCP (servers "MUST validate" tokens) want the check at the receiver. No guide for agents was found that lets services drop it. The cheap form is [page 11's condition 2](11-central-gateway-design.md#recommendation): each keeps its list of callers |

<a id="recommendation"></a>
## Recommendation

**Stay with the design. Change one thing, if it can be shown to be light: a gateway for each session.** [I, medium]

```mermaid
flowchart LR
  A["Session A"] --- GA["Gateway of A<br/>A's rules and keys"]
  B["Session B"] --- GB["Gateway of B<br/>B's rules and keys"]
  GA --> NET["Internet, GitHub, Claude"]
  GB --> NET
  GA --> T["Gateway of the<br/>trusted side"]
  GB --> T
  H["Program on the host"] -- "unix socket" --> T
  T --- S["Services, each with<br/>its list of callers"]
```

**What it gains over one gateway for all sessions:**

- No rule by address for sessions. A forged address (ASM-131) and a block used again (ASM-136) no longer matter there.
- A gateway taken over, flooded (ASM-135) or wrongly set hurts one session. It holds that session's keys alone, though Claude's login is the same for all.
- Each file is short and the same for everybody but for its role. It starts and ends with the session.

**What it costs:**

- A container more for each session. The maker measured agentgateway at [26 MiB on average, 34 at the peak](https://agentgateway.dev/blog/2026-08-13-benchmarking-agentgateway-vs-litellm-rust-mode.md), so some 1 GiB for thirty [E].
- **Updates are harder**: a fix reaches a running session only when its gateway is exchanged, which cuts or hands over open connections ([lab/085](../../../lab/085-gateway-restart/README.md)), once for each.
- The log is spread over many containers, and a browser's way into a session has one hop more.
- The trusted side must learn which session a gateway speaks for. Simplest is a name that the session's gateway writes. A gateway taken over could then lie about it; a client certificate in the gateway, not in the session, would stop that.

**If ASM-137 is refuted, or this is one part too many: two gateways**, as page 11 recommends. The rest of page 11 stands, with the services' lists and the handshake kept until last.

**Not recommended:** OAuth or SPIRE between our own containers, a policy engine, narrowing tokens, eBPF. Each solves a problem of many teams, machines or companies. Look again when the sandbox spans several machines or serves several people.

### To be shown first

**ASM-137**: thirty gateways of their own beside thirty sessions stay light, start fast and keep apart. [Row](../../assumptions.md). What page 11 lists stays as it is; ASM-131, 135 and 136 then concern the trusted side alone. The relay for the host belongs to the second PoC's "way in from the host".

### Decisions for the user

1. **A gateway for each session, two, or one?** Recommended: one for each session if ASM-137 holds, else two.
2. **The container alone as the caller, with a container of its own where a plugin's rights must differ?** Recommended. No token.
3. **A unix socket as the way in from the host?** Recommended.
4. **Do the services keep their lists of callers?** Page 11 recommends it, and the guidance for agents agrees.

**Confidence:** high on what each product documents; high that a proxy outside the sandbox is the common form; medium on the two families as a whole, since products not found may differ; medium on a gateway for each session, which rests on a maker's figure and no run of ours.

**Open questions:** how Docker Sandboxes' proxy tells sandboxes apart; the agencies' text in the original; how many of those with "workload identities" mean SPIFFE; whether any product names many sandboxes by address behind one proxy.
