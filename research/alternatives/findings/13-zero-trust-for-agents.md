**Feasibility:** open

# What else enforces zero trust for agents?

Written 2027-01-02, all sources read that day; [list](../sources.md#zero-trust-agents) · [plan](../plan.md#follow-up-zero-trust-agents). It goes on from [page 11](11-central-gateway-design.md) (the user's design) and [page 12](12-mesh-for-docker.md) (meshes). Nothing was run, nothing is decided. The PoC of the design, finished the same day: [page 14](14-central-gateway-poc.md).

**The user's question:** "Research first if there are any other mechanisms commonly used to enforce some kind of zero trust like architecture in the era of agents."

Marks: **[F]** read in the source linked; **[I]** our inference; **[E]** estimate.

## Answer

**Yes, and they come in two families. Yours belongs to the first.**

1. **Products that run untrusted agents shut them in, and a proxy outside decides where they may go.** Anthropic, OpenAI's Codex, GitHub, Docker, OpenShell, Cloudflare, Vercel and E2B have a form of this. In most of them the proxy also adds the keys ([which](#mechanisms)). The agent itself carries no identity.
2. **Companies with many agents and teams give each agent a cryptographic identity**, and a gateway and the services check it. Google, Microsoft, AWS and Uber do this. It needs an identity provider or a cloud, and at Uber also code in each agent.

**So the mechanism is the right one, and nothing found replaces it at a cost that fits one machine.** It also has a shipped precedent, which page 11 had not found: **E2B runs one proxy for many sandboxes and knows each by its address.** OpenShell on Docker and GitHub do it the other way, with a proxy for each sandbox. **Practice does not settle which is better.**

**Recommendation: stay with the design, in page 11's form: two gateways**, one for the sessions and one for the trusted side. A gateway for each session is the stronger form, and the way back if the shared one proves too weak ([why not at once](#recommendation)).

**Where the guidance is stricter than page 11 said:** Anthropic's own zero trust guide calls network segmentation "a backstop, not the primary boundary" and wants each service to accept connections "only from the specific callers its policy names". That speaks for the services' lists of callers, and against the address alone as identity on the trusted side.

<a id="mechanisms"></a>
## The mechanisms

"Common" is our judgement [I] from shipped products and documented use.

### Shut in, with a proxy outside · the common form for coding agents

| Who | State [F] | How the sandbox is cut off | How the proxy knows the sandbox | Keys, by the source cited [F] |
|---|---|---|---|---|
| **[OpenShell](https://docs.nvidia.com/openshell/latest/about/architecture)** v0.1.15, on Docker | Released | "Workload container has networking turned off"; a unix socket leads to a supervisor | **A supervisor container for each sandbox.** On Kubernetes one may be shared | Placeholders inside, real ones added outside |
| **[E2B](https://github.com/e2b-dev/runtime/blob/a5ac7e5234cfa3a20a635e86f87ff7c5106ce321/packages/orchestrator/pkg/tcpfirewall/proxy.go#L279-L281)** | Shipped, hosted; the source is open | A microVM in a network namespace of its own | **By its address, in one proxy for all sandboxes of a host** ([below](#e2b)) | [Added by the proxy](https://docs.e2b.dev/network/internet-access) |
| **[GitHub's agent firewall](https://github.com/github/gh-aw-firewall)** v0.30.7 | "Part of GitHub's explorations" | A Docker network with a Squid proxy | **Three containers for each run**: agent, Squid, a proxy with the model's keys | The model's keys outside |
| **Anthropic's [sandbox-runtime](https://github.com/anthropics/sandbox-runtime)** v0.0.84, used by Claude Code | "Beta Research Preview" | Network namespace removed; unix sockets mounted in, bridged by `socat` | The socket | Can be masked and added by the proxy; for HTTPS that needs its TLS termination, marked experimental |
| **Anthropic's [deployment guide](https://code.claude.com/docs/en/agent-sdk/secure-deployment)** | Advice, no product | `docker run --network none` and a mounted socket | The socket | "The recommended approach is to run a proxy outside the agent's security boundary that injects credentials" |
| **[Codex](https://github.com/openai/codex/blob/main/codex-rs/linux-sandbox/README.md)** on Linux | Shipped | Own network namespace, a "TCP->UDS->TCP routing bridge" to the proxy | The bridge | **Not shown that the proxy adds any.** In the cloud, secrets are [removed](https://learn.chatgpt.com/docs/environments/cloud-environment) before the agent starts |
| **[Docker Sandboxes](https://docs.docker.com/sandboxes/security/isolation/)** | Shipped | A microVM with a network of its own | Not found in its pages | Added by the proxy on the host |
| **[Cloudflare](https://developers.cloudflare.com/sandbox/sdk/guides/outbound-traffic/)**, **[Vercel](https://vercel.com/docs/sandbox/concepts/firewall)** | Shipped, hosted | The platform's network | Cloudflare hands the proxy's code a `containerId`; Vercel: not looked for | Added outside. [Daytona](https://www.daytona.io/docs/en/secrets/) and [Modal](https://modal.com/docs/guide/sandbox-networking) (beta) document the same |

**What they share** [I, medium]: whoever starts the sandbox decides how it is known, and the **agent** holds nothing that proves it. That is the design's idea too. It does not mean that no sandbox holds a secret: **OpenShell keeps a TLS key inside**, by which the supervisor knows the sandbox, and its runtime there "protects its TLS private key … from the agent" [F].

<a id="e2b"></a>
**E2B, the precedent for one shared gateway** [F, source at `a5ac7e52`]. Its proxy on the host looks a sandbox up [by the source address](https://github.com/e2b-dev/runtime/blob/a5ac7e5234cfa3a20a635e86f87ff7c5106ce321/packages/orchestrator/pkg/sandbox/map.go#L227-L240) and refuses an unknown one. Two details matter to us:

- **The address is given outside the sandbox's reach**: a rule in the network namespace around the microVM [rewrites it](https://github.com/e2b-dev/runtime/blob/a5ac7e5234cfa3a20a635e86f87ff7c5106ce321/packages/orchestrator/pkg/sandbox/network/network.go#L280), and root in the sandbox cannot change that rule. Ours can choose its own address, as the container owns its end of the network. What does the same job in the design is strict `rp_filter` in the **gateway's** container, also out of the session's reach. What becomes of an E2B packet with a forged source was not looked for.
- **Addresses are used again there too**, so its limits count by a name for each life of a sandbox: "the IP is reused … only LifecycleID is unique". That is our ASM-136.

*For ASM-131:* nothing to add to it. It tests just this, that the check outside the session holds. If it is refuted, E2B's way is the next one to try before certificates: a rule of ours outside the container that ties each network to its address. On Docker that is root's firewall rule for each session, so more than a setting [I].

### Identity for agents · common in clouds and large companies, not on one machine

| Mechanism | State [F] | Needs |
|---|---|---|
| **[Google's Agent Identity](https://docs.cloud.google.com/iam/docs/agent-identity-overview)** with [Agent Gateway](https://docs.cloud.google.com/gemini/platform/govern/gateways/agent-gateway-overview) | Shipped, parts in preview. A SPIFFE name and a certificate for each agent; the gateway enforces, closed by default | Google's cloud |
| **[Microsoft Entra Agent ID](https://learn.microsoft.com/en-us/entra/agent-id/what-is-microsoft-entra-agent-id)** | Shipped, for all Entra customers; more control needs further licences | Entra |
| **[AWS AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-inbound-auth.html)** | Shipped. Its gateway takes a JWT or an AWS identity | AWS |
| **[Uber](https://www.uber.com/us/en/blog/solving-the-agent-identity-crisis/)**: SPIRE for the workload, a token service for the agent, an MCP gateway that checks | In use by "thousands of internal agents". The best documented case found. **It needs code in the agents** ([below](#uber)) | SPIRE, a token service, a registry, its own SDK |
| **SPIFFE/SPIRE** v1.17.0 | In production at Uber. On Docker its agent wants Docker's socket ([page 12](12-mesh-for-docker.md)) | A server and an agent |
| **OAuth between agents** | [RFC 8693](https://datatracker.ietf.org/doc/rfc8693/) (token exchange) and [RFC 9449](https://datatracker.ietf.org/doc/rfc9449/) (DPoP, tokens bound to a key) are standards. For agents all are **drafts**: [AIMS](https://datatracker.ietf.org/doc/draft-ietf-wimse-aims/) 01, [transaction tokens](https://datatracker.ietf.org/doc/draft-ietf-oauth-transaction-tokens/) 11, [identity assertion](https://datatracker.ietf.org/doc/draft-ietf-oauth-identity-assertion-authz-grant/) 06 | An authorization server |
| **[MCP's authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)**, version 2026-07-28 | Part of the specification, **optional**, for HTTP alone. Dynamic client registration is deprecated in favour of client ID metadata documents, themselves [a draft](https://datatracker.ietf.org/doc/draft-ietf-oauth-client-id-metadata-document/) | An authorization server |
| **Attestation by hardware** | Anthropic's guide has it in its highest tier alone, "aspirational" for most | TPM or the like |

<a id="uber"></a>
**Uber looked at agentgateway and went another way** [F]: it "considered building/adopting agentgateway" between agents, then put the solution into its SDK, since passing on who acts for whom "required support in the agent application layer … rather than relying only on an external proxy". *For us* [I, medium]: a gateway alone sees the caller and not the one behind it. As long as "session A calls" is all that a rule needs, containers can carry application code alone. Once a service must know **for whom** a trusted part acts (the confused deputy, [page 11](11-central-gateway-design.md)), the application has to pass that on. Today that is the session's ID in the request.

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
| **OWASP**, [Top 10 for agentic applications](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/) and [cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html) | Published | A policy enforcement point before each tool call, a sandbox for each session, limits on the way out. And, **on messages between agents**: "enforce the sender's permissions at the receiving service" |
| **Six agencies (CISA, NSA and others)**, [Careful adoption](https://www.cisa.gov/resources-tools/resources/careful-adoption-agentic-ai-services) | Guidance, updated December 2026. **Its text could not be fetched; this is by two reports, both by vendors of such products ([1](https://www.neo.ai/blog/agentic-ai-security-harness-joint-guidance), [2](https://securityboulevard.com/2026/12/agent-harness-security-what-the-updated-five-eyes-agentic-ai-guidance-asks-for/))** | Limits enforced by the harness "or surrounding infrastructure, not by model judgement alone"; a central decision point for each request |
| **AIMS**, the IETF's working draft | Draft, informational | "Static API keys are an antipattern for agent identity"; short-lived credentials |

**All agree on** a decision outside the agent, for each action, with short-lived keys. The design does that. **Some disagree with it on two points**: NIST, Anthropic and OWASP want a cryptographic identity, and Anthropic wants the check at the receiver for all services, OWASP between agents.

*How far that applies* [I, medium]: these texts are for companies with many teams, services and machines. Anthropic's reason is that an attacker who reaches a segment gets through "if the services on the other side accept any caller from that network". OWASP's sentence is about agents that write to each other. It carries over to a session's calls into our services and to a lead's calls, where the sender is untrusted; for calls among our own trusted services it is an analogy, no more. A network with a single client leaves less room for that, but a gateway with a wrong rule is just such a caller.

<a id="table"></a>
## Alternative, or beside it?

"Code or secrets" means in the application's containers. Weights for tens of containers on one machine [E].

| Mechanism | Job it would do | Against the design | Code or secrets | Needs besides | Weight here |
|---|---|---|---|---|---|
| **A gateway for each session** | Who calls (sessions); agents kept apart | **Changes it**, away from one central component | None | Nothing new | A container for each session, [some 15 to 35 MiB](#memory) |
| **One proxy, sandboxes by address** (E2B) | Who calls | **Is the design** | None | A check of the address outside the sandbox | One container |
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
| **How does a program on the host get in?** | **No, practice goes both ways.** Docker's own way in is a unix socket, and [MCP's security advice](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices) names a token or a unix socket for local servers. **OpenShell uses a client certificate**, by default, over `https://127.0.0.1:17670` ([its page](https://docs.nvidia.com/openshell/latest/how-it-works/gateways/authentication.md)). **Recommended here: the socket** [I], for two reasons of our own: one user, whom the kernel names, so there is no secret to keep or renew; and we do it already (SEC-125). *Trade-off:* agentgateway v1.9.0 listens on IP addresses only, so a small relay stands before it, while it checks client certificates itself ([lab/078](../../../lab/078-gateway-who-calls/README.md)). Since then **both were run from the host** and each refused another local user; the relay is one container ([lab/093](../../../lab/093-from-the-host/README.md)) |
| **One gateway or two?** | **No.** E2B has one for many, OpenShell on Docker and GitHub one for each. None was found that puts its own trusted services behind the same proxy as the sandboxes, which speaks for **at least two** [I, medium] |
| *Unusual:* **one shared proxy** | **No.** For sandboxes it is less unusual than page 11 said, by E2B. For all internal traffic no example was found still. Istio's warning ([page 11](11-central-gateway-design.md#against)) stands, and OpenShell on Docker heeds it |
| *Unusual:* **the address as identity** | **For sessions: it has a precedent**, where the address is checked outside the sandbox. **For the trusted side: no.** Common there is a certificate or a token, a secret in each container, as today's handshake is. None does it cheaper |
| *Unusual:* **services that check nothing** | **Yes, against it.** Anthropic asks for the check at the receiver, OWASP does between agents, and MCP where its authorization is used (servers "MUST validate" tokens). No guide for agents was found that lets services drop it. The cheap form is [page 11's condition 2](11-central-gateway-design.md#recommendation): each keeps its list of callers |

<a id="recommendation"></a>
## Recommendation

**Stay with the design, with two gateways as page 11 recommends. Hold a gateway for each session ready as the stronger form.** [I, medium]

**Why not one for each session at once?** It is safer, and it goes further from what you decided.

| | Two gateways | One for each session, and one for the trusted side |
|---|---|---|
| **Your "one central component"** | Bent a little: two, from one generator | **Given up in the running system**: some thirty and one. Central are only the generator and the image |
| **Taken over, flooded or wrongly set** | All sessions' keys and paths | One session's keys; Claude's login is the same for all |
| **Who calls** | By address: ASM-131 and ASM-136 must hold | No question, one client each |
| **Updates**, about one a month | Two handovers | **One for each running session**, each cutting or handing over open connections ([lab/085](../../../lab/085-gateway-restart/README.md)) |
| **Log** | Two places | One for each session |
| **Who the session is, towards our services** | The gateway writes it | Each gateway writes it, and one taken over could lie, unless it holds a certificate |
| **Precedent** | E2B, for the sessions' part | OpenShell on Docker, GitHub |

**Take the second form if** ASM-131 or ASM-135 is refuted, or if you hold it unacceptable that one broken gateway gives up all sessions' keys.

<a id="memory"></a>
**Its memory is not what speaks against it** [F, figures; E, sum]. The maker's figures are for v1.4.0: 26 MiB on average and 34 at the peak in a 3-second run at full load with three samples, 13 and 17 MiB in 30 seconds at 900 requests a second ([benchmark](https://agentgateway.dev/blog/2026-08-13-benchmarking-agentgateway-vs-litellm-rust-mode.md)). Our second PoC measured 16 MiB for one v1.9.0 gateway on 62 networks ([lab/090](../../../lab/090-many-networks/README.md)). So thirty would take about 0.5 GiB, 1 GiB at full load. None of these measured thirty side by side.

<a id="departures"></a>
### Where this goes against what you decided

| You decided | What is recommended | Price of following you to the letter |
|---|---|---|
| **One central component** | Two gateways | A session that breaks it has the trusted side too |
| **Containers carry application code alone** | Each service keeps its list of callers for each op, a few lines | One wrong rule opens an op, and [rules fail without a word](11-central-gateway-design.md#defence-in-depth) |
| **The gateway replaces the services' own handshake** | **Keep it for now; do not replace it by the address alone** | The trusted side would know its callers by less than today |

**The handshake, in full** [I, medium]. Page 11 says it goes last; this page says what should take its place.

- **Keeping it costs** about 240 lines of our own security code and a key in each container. And it costs the design's aim there: the handshake runs from end to end, so a gateway between sees who connects and **not which op** (shown since in [lab/088](../../../lab/088-own-wire-through/README.md)). Rules by op at the gateway and today's handshake exclude each other.
- **Replacing it by the address** is the simplest and meets "only application code". The guidance for agents is against it, and it is weaker than what runs today.
- **Replacing it by a client certificate that the gateway checks** gives rules by op and a proof. It leaves a key in each container, but no code of ours for it.

**So: sessions first, with the trusted side as it is. When that side is to move to the gateway, by certificate rather than by address.** Until then only the sessions' gateway runs; the second comes with that move.

### To be shown first

For the two gateways: what page 11 lists, ASM-131 to ASM-136. For the stronger form alone: **ASM-137**, thirty gateways beside thirty sessions stay light, start fast and keep apart ([row](../../assumptions.md)). It need not be tested unless you want that form. The relay for the host has been shown by the second PoC (lab/093). That PoC decided none of ASM-131 to ASM-137 ([what it adds to each](14-central-gateway-poc.md#assumptions-touched)).

**Not recommended:** OAuth or SPIRE between our own containers, a policy engine, narrowing tokens, eBPF. Each solves a problem of many teams, machines or companies. Look again when the sandbox spans several machines or serves several people.

### Decisions for the user

All open; beside the PoC's and page 11's recommendations in [one table](14-central-gateway-poc.md#decisions).

1. **One gateway, two, or one for each session?** Recommended: two, one for the sessions and one for the trusted side. That answers a takeover; the PoC's two identical ones standing answer a crash. One for each session is safer and gives up "one central component".
2. **The container alone as the caller, with a container of its own where a plugin's rights must differ?** Recommended. No token.
3. **The way in from the host: a unix socket or a client certificate?** Recommended: the socket. Both are in use.
4. **Do the services keep their lists of callers?** Recommended: yes, against "only application code".
5. **The handshake on the trusted side: keep, or replace by address or certificate?** Recommended: keep it for now, later a certificate. The price is a key in each container, and no rules by op at the gateway until then.

**Confidence:** high on what each product documents; high that a proxy outside the sandbox is the common form; medium on the two families as a whole, since products not found may differ; medium on two gateways before one for each session, which weighs your aim of one component and the updates against a smaller loss when one breaks.

**Open questions:** how Docker Sandboxes' proxy tells sandboxes apart; the agencies' text in the original; how many of those with "workload identities" mean SPIFFE; whether E2B drops packets with a forged source; whether anybody puts trusted services and sandboxes behind one proxy.
