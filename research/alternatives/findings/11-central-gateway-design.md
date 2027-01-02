**Feasibility:** open

# Everything through agentgateway, on the trusted side too

Written 2027-01-02, all web sources read that day; ours at `e052d4ce`. [Plan](../plan.md#follow-up-central-gateway) · [sources](../sources.md#central-gateway). It goes on from [page 10](10-agentgateway-policy-point.md), which looked at sessions against the rest only. **Nothing was run for this page.** A second PoC tested the design at the same time. Its results are on [page 14](14-central-gateway-poc.md); **where they answer or correct something here, the place says so** ("PoC:").

**The user's question:** "Also evaluate this approach. Is this a common pattern? What problems might arise with it?" **The approach**, decided by the user to be tried: "The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."

Marks: **[F]** read in the source linked; **[I]** our inference; **[E]** our estimate.

## Answer

**Is it common? Its parts are, the whole is not.** One enforcement point between segmented parts, a gateway that holds the keys for the way out, and security taken out of the applications are all textbook. Three things are unusual, and each has its critics: **one shared proxy for all internal traffic** (Istio, for its own case), **the network address as the only proof of who calls** (NIST, Google, MITRE), and **services that check nothing themselves** (OWASP; NIST allows it where nothing can go round the gateway). [How far each applies here](#against) differs.

**Is there a light mesh for Docker instead?** None that is also common: [page 12](12-mesh-for-docker.md). **Other mechanisms for agents?** [Page 13](13-zero-trust-for-agents.md).

**What could go wrong?** Three problems weigh most:

1. **One mistake opens everything.** Today an agent that wants the sandbox service lacks a network path, lacks a key, and is refused by the op. In the design one rule stands in for all three.
2. **The gateway is the prize and the bottleneck.** It reads hostile input, holds every key it adds and sits on every network. And by our own rules an outage of more than 8 s would close every open run.
3. **Security fixes come with breaking changes.** All 18 published advisories were fixed in a new minor version, about one a month, and not by a patch to an older one.

**Is it sound here? Yes, under five [conditions](#recommendation).** The two that matter most keep the design and cost little: **run two gateways, one for sessions and one for the trusted side**, and **let each service go on checking its own list of callers**.

## Is it a common pattern?

| Established pattern | What its source says | The user's design |
|---|---|---|
| **Policy enforcement point** (zero trust) | Each access is decided by policy and enforced at a point in its way; the zone trusted behind that point "must be as small as possible" ([NIST SP 800-207](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-207.pdf), 2 and 3) [F] | **The usual thing.** The gateway is the enforcement point, our generator of its rules the administration. With a network for each container that zone is one container |
| **Micro-segmentation by a gateway** | Resources "on a unique network segment protected by a gateway security component", which may be "the sole PEP component" (800-207, 3.1.2) [F] | **Nearest match**, and the best name for it. But that text adds that it "requires an identity governance program" |
| **Hub and spoke** with a central firewall | Spokes reach each other through a firewall in the hub ([Azure](https://learn.microsoft.com/en-us/azure/architecture/networking/architecture/hub-spoke)) [F] | **The same shape**, one level up: requests in place of packets |
| **Egress gateway** | May "present a set of credentials … on behalf of the application so that the application does not need to handle them" ([NIST SP 800-207A](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-207A.pdf), 4.5) [F] | **The usual thing**, and what our credential proxy is today |
| **API gateway** | One entrance for clients from outside ([Azure](https://learn.microsoft.com/en-us/azure/architecture/microservices/design/gateway), [microservices.io](https://microservices.io/patterns/apigateway.html)) [F] | Usual at the edge. Between internal services it is not what these pages describe |
| **Service mesh** | Takes security out of the applications, as the user wants ([Cilium](https://docs.cilium.io/en/stable/network/servicemesh/)). But with many proxies: one beside each workload ([Linkerd](https://linkerd.io/2/reference/architecture/), [Istio](https://istio.io/latest/docs/overview/dataplane-modes/)), or a thin one for each machine and a full one for each group ([Istio ambient](https://istio.io/latest/docs/ambient/overview/)) [F] | **Same aim, other build**: one full proxy for all |
| **Workload identity** (SPIFFE, mTLS) | A workload proves who it is with a short-lived document ([SPIFFE](https://spiffe.io/docs/latest/spiffe-about/spiffe-concepts/)) [F] | **Left out on purpose**: nothing is minted |

<a id="against"></a>
### Where the literature warns, and how far it applies here

- **One full proxy for many identities.** Istio's security reasoning for its ambient mode has a heading "Avoiding multi-tenant L7 proxies": to put several identities with their policies into one leads to "unfair cost attribution at best and total proxy compromise at worst" ([Istio, 2022](https://istio.io/latest/blog/2022/ambient-security/)) [F]. The nearest warning to the design.
  *How far it applies* [I, medium]: Istio explains there why its own proxies on Kubernetes are one for each identity, with "distinct complex policies and customizations", and code of the users' own in the proxy (Wasm, Lua).
  **Does not carry over:** sharing of costs, customizations of several teams, foreign code in the proxy. Here one generator writes all rules, of one kind.
  **Carries over:** reading HTTP is the part with the most holes, it is done for hostile callers, and who takes the proxy over has all that it holds for everybody.
  **Two instances answer this only in part.** They keep the sessions away from the trusted side. The sessions' own instance still serves every session, each an untrusted identity with rules of its own: taken over by one, it gives up the keys and paths of all the others. Only an instance for each session would meet Istio's point. That is one container more for each, and is not recommended now: the keys there are short-lived, and all sessions are one user's.
  **Taken up again the same day:** [page 13](13-zero-trust-for-agents.md#recommendation) finds both forms in use: E2B has one proxy for many sandboxes and knows them by address, OpenShell on Docker and GitHub give each its own. It keeps to two instances here, with one for each session as the stronger form (ASM-137).
- **The network as identity.** "Network location alone does not imply trust" (800-207, 2.1, tenet 2). Google's production relies on service identity "rather than the location in the production network, such as IP address" ([BeyondProd](https://cloud.google.com/docs/security/beyondprod)). An address "should not be the single factor" ([CWE-291](https://cwe.mitre.org/data/definitions/291.html)) [F].
  *How far it applies* [I, medium]: these warn of networks that many share, where being inside is the proof. Here each network has one client, and root's broker decides which. That is nearer to a name given by whoever starts the container. It holds only as long as nobody can send with another's address, and a strict reading of "zero trust" is still not met. **So "zero trust" describes the rules of the design, not its way of knowing who calls.**
- **Services without checks of their own.** "Each service must enforce access to its protected operations, including internal calls"; gateway checks "complement these controls" ([OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Microservices_Security_Cheat_Sheet.html)). **NIST differs**: the gateway "can be leveraged to centralize enforcement of authentication and access control for all downstream microservices, eliminating the need to provide authentication and access control for each of the individual services". Its condition: as anything well placed on the network could then connect past the gateway, "mitigating controls such as mutual authentication should be leveraged". It puts the coarse "Permit to Call" at the gateway and finer, business-related decisions nearer to the service ([SP 800-204](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-204.pdf), 4.1, MS-SS-2) [F]. **The two sources contradict each other here.**
  *How far it applies* [I, medium]: NIST's condition is what a network for each container is meant to meet, by another means than the one it names; shown in a sandbox (079) and, by the PoC, on a virtual machine with plain `dockerd` (ASM-130, `doable`, 095). So **by NIST the design is permissible**, with who owns which session left to the service. OWASP's reason carries over as far as a gateway's yes does not prove that the op is allowed, which matters where a rule is wrong; its concern with objects, tenants and business rules is small here, with one user, but for sessions among each other.
  Checks of another kind stay with the services in any case: injection, encoding and the like are not done by a gateway (the same paper, 3.2) [F].
- **Logic in the middle.** "Smart endpoints and dumb pipes" ([Fowler and Lewis](https://martinfowler.com/articles/microservices.html)) and Thoughtworks' "[overambitious API gateways](https://www.thoughtworks.com/radar/platforms/overambitious-api-gateways)" warn of **business** logic there; the latter grants gateways "authentication and rate limiting" [F]. Who may call which op is fine by that. Who owns which session, and `maxSessions`, is not, and the gateway [cannot do it anyway](10-agentgateway-policy-point.md#ours).

**In its favour**, from the classic list of design principles: complete mediation, every access checked, and economy of mechanism, one small thing to inspect ([Saltzer and Schroeder, 1975](https://web.mit.edu/Saltzer/www/publications/protection/Basic.html)) [F]. The same list has "least common mechanism", which speaks against one shared by all. And agentgateway is not small: about 220,000 lines of Rust in its main crate, tests included [F, counted].

### What agentgateway is meant for

Its [introduction](https://agentgateway.dev/docs/standalone/latest/documentation/about/introduction.md) calls it "AI-first" and a "general-purpose HTTP and gRPC data plane" that can "also front ordinary APIs and microservices" [F]. So internal traffic is within its purpose. Examples that come near:

| Example | How near |
|---|---|
| [OpenSandbox](https://agentgateway.dev/docs/standalone/latest/integrations/opensandbox.md): the one way out for agents' sandboxes on Docker | **Nearest.** Way out only. It knows a sandbox by **a shared token and a header that a helper container adds**, not by address, and takes `NET_ADMIN` and `NET_RAW` from the sandbox |
| [Egress proxy](https://github.com/agentgateway/agentgateway/tree/v1.9.0/examples/traffic-egress-proxy) | The way out, without callers |
| [NetBird agent network](https://github.com/agentgateway/agentgateway/tree/v1.9.0/examples/netbird-agent-network) | NetBird decides who calls; the gateway trusts its headers and asks that only NetBird can reach it |
| [Tailscale](https://github.com/agentgateway/agentgateway/tree/v1.9.0/examples/traffic-tailscale-auth) | Identity looked up from the connection, closest in spirit |
| [OpenShell](https://github.com/agentgateway/agentgateway/tree/v1.9.0/examples/openshell) | Only the entrance to OpenShell, no policy between its parts |

**Not found:** an example or a report of agentgateway, or another single gateway, as the only security of all internal traffic with the address as identity. We would be the first we know of.

## Problems that may arise

For this case: one user, one machine, tens of containers. Likely and bad are estimates [E].

<a id="defence-in-depth"></a>
### 1. One mistake opens everything · likely, very bad

Between an agent and the sandbox service stand three things today: no network joins them (the agent's has the credential proxy and, for a lead, the delegation service), no handshake without the key (SEC-97), and each op's own list of callers (SVC-27). The design leaves one. How agentgateway's rules can fail open, all [F]:

| Trap | Source |
|---|---|
| **No rules means allowed.** So does a list of `deny` rules that none matches | [HTTP authorization](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authorization/http-authz.md) |
| **A `deny` rule that cannot be evaluated denies nothing.** The schema itself advises against `deny` | the same page; [`authorization.rs`](https://github.com/agentgateway/agentgateway/blob/v1.9.0/crates/agentgateway/src/http/authorization.rs) |
| **`allow` rules attached at the same phase widen each other**: "allow rules are OR'd across both". A general `allow` beside a strict one opens the strict one. Only `require` narrows | the same file, [`binds.rs`](https://github.com/agentgateway/agentgateway/blob/v1.9.0/crates/agentgateway/src/store/binds.rs) |
| **Validation finds wrong syntax, not rules that fail** when a request comes: "Test a new rule against real traffic before you rely on it" | [Network authorization](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authorization/network-authz.md) |
| **Nothing counts such failures**; a metric is only asked for | [#4583](https://github.com/agentgateway/agentgateway/issues/4583) |
| A policy whose target matches nothing is ignored; seven settings have to differ from the default | [page 10](10-agentgateway-policy-point.md#defaults), [page 14](14-central-gateway-poc.md#settings) |
| **A mistake in a rule is the user's own**, not a vulnerability; so is a documented dangerous default | [its security policy](https://github.com/agentgateway/agentgateway/blob/v1.9.0/SECURITY.md) |

*Lessens it:* `allow` rules on every route, `require` for what must always hold, never `deny`; one generator for all rules; a program that asks for every pair of caller and op and expects a refusal by default (ASM-132); and the services' own lists kept (ASM-133).

### 2. The gateway taken over · unlikely, very bad

It would give an attacker every key it adds, every caller's name, and a path to every container. NIST names this risk for the deciding component of any zero trust design (800-207, 5.1) [F]. Today the nearest equal is the credential proxy, which has the keys it adds but no path as the driver to the other services [I]. The **18 advisories** in ten months ([list](https://github.com/agentgateway/agentgateway/security/advisories)) were 1 high, 15 medium, 2 low [F]. None lets a request through the gateway run code in it. One could, by its admin page, from a browser on the same machine ([GHSA-whx2](https://github.com/agentgateway/agentgateway/security/advisories/GHSA-whx2-22m8-f79h)); its admin port is on loopback inside its container here. The high one and several others are **rules passed by**:

- MCP sessions carried over to a route with other rules: three advisories, one the high one ([GHSA-mvgg](https://github.com/agentgateway/agentgateway/security/advisories/GHSA-mvgg-jvj2-4frq)). Matters if orchestrators' tools go by MCP.
- `CONNECT` passed the ban on loopback ([GHSA-8qfj](https://github.com/agentgateway/agentgateway/security/advisories/GHSA-8qfj-9cv9-8898)), and headers with invalid bytes were invisible to rules but sent on ([GHSA-p599](https://github.com/agentgateway/agentgateway/security/advisories/GHSA-p599-486r-7964)). **Both are in our kind of setup.**
- Four concern only several administrators on one Kubernetes, four more features that the design does not use (LLM translation and model limits, OpenAPI as MCP). **About half could have mattered here** [I].

*Lessens it:* **two instances**. The one that sessions reach holds only the sessions' short-lived keys and is on no network with the other services than those a session may use. GitHub's App key, the Google signing key and the refreshing of Claude's login stay outside both.

<a id="outage"></a>
### 3. The gateway down · likely now and then, bad

Everything stands still, as meant. **But a run dies of it** [I, high, from our requirements]: a service closes a run 8 to 10 s after the last connection that held it has ended (SVC-34). The long grace, 30 to 90 s, counts from a restart of **the service** (SVC-37), and the service would not have restarted. Today one service's outage is one service's; here all connections end at once. In lab/085 a crash took 1.0 s and a restart 3.9 s, measured with one session. **PoC: at 62 networks a crash took about 8.7 s** ([lab/091](../../../lab/091-all-depends-on-it/README.md)), since Docker puts the restarted container on its networks one by one. So not even a plain crash passes safely, and a wrong setting, a full disk or a slow start does not. That breaks SVC-38 in spirit.

*Lessens it:* a longer grace, or one that counts from the gateway's return; always a handover, never a restart (PoC: no new call failed, nor with two identical ones standing and one killed); the last good configuration kept to start from. A broken file leaves the old rules in force while it runs (081), but at a start there are no old ones [I].

### 4. One session hurts the others · possible, moderate

All share its memory and processor. Three of the latest advisories are about exhausting them (LLM translation, `map` and `filter` in rules, metric labels) [F]. An agent's runaway loop is enough; it need not be an attack. *Lessens it:* limits on connections and bodies, a memory limit, and the two instances, so that the trusted side goes on (ASM-135).

<a id="identity"></a>
### 5. Identity by network · unlikely if set up right, very bad

- **Another's address.** agentgateway's rules know `source.address`; that it can tell the **interface** a connection came by was not found in its documentation or source [F]. On isolated networks lab/028 showed a client with `NET_ADMIN` completing connections under an address of another network, against a listener bound to one interface. Against a plain listener, which agentgateway's is by default, all attempts failed, as did the one in 078. **Strict `rp_filter` stopped all of them.** Our services have it today (SEC-107); the PoC's stand does not. **It belongs on the list of settings** (ASM-131). PoC: not tried, its stand leaves `rp_filter` as Docker sets it.
  [Earlier research](../../compose-stack/findings/03-identity.md#can-the-users-condition-be-met) had concluded "never by the peer address", only by interface (its C4). The design goes back on that; strict `rp_filter` is what makes it defensible.
- **An address used again.** A session ends, its block goes to another, and the old rule still stands: the new one has the old one's rights. *Lessens it:* take the rule away before the network; blocks given out in turn (ASM-136).
- **More than one caller in a container.** A run's container is `driver` and `holder`; its executor's holds the names of all its plugins and its agent; `jobs` likewise. A network gives all of them one name. Little is lost: among plugins of a run the names are a guardrail already (SVC-33). But a service can no longer tell, and the log no longer says, which plugin asked. Needed is a container for each caller that must differ.
- **Docker's own promise.** For the `isolated` mode its documentation says that the host gets no address on the bridge ([port publishing](https://docs.docker.com/engine/network/port-publishing/)) [F]; a promise that networks are a security boundary against a hostile container was not found. Two past gaps: DNS leaked out of internal networks ([CVE-2024-29018](https://github.com/moby/moby/security/advisories/GHSA-mq39-4gv4-mvpx)), and a reload of firewalld removed the walls between networks, **but not for internal ones** ([CVE-2025-54410](https://github.com/moby/moby/security/advisories/GHSA-4vq8-7jfc-9cvp)). Engine 28, which we demand, has both fixed. IPv6 is off in our networks, and the broker checks it (SEC-105).

### 6. The confused deputy · possible, bad

A trusted part is allowed somewhere and an untrusted one tells it where to go ([CWE-441](https://cwe.mitre.org/data/definitions/441.html)). **The gateway itself is the first candidate**: with a `dynamic` backend it connects where the client says, from a place on every network. Its defaults bar loopback and link-local addresses only [F]. Then the web driver, which fetches from demos, and the jobs that fetch what a project names. The gateway sees the trusted caller, never the one behind it. *Lessens it:* private ranges blocked, `dynamic` on the sessions' instance alone, services that take a session's ID and not an address. **PoC:** a misled broker was refused at the gateway, as long as it belongs to one run; one broker for all runs reached the other run ([lab/089](../../../lab/089-into-a-session/README.md)). The web driver and the jobs were not tried so.

### 7. What is not HTTP · certain, moderate

- **Our services.** 95 ops, about 15 of them streams or tunnels [F, counted in `src/services` without tests], would move to HTTP. Requests are easy; what lasts is not: `hold_run`, executors, holders and tunnels need their own check that the other end is alive (SVC-79), through a hop that can stay up while the far side is gone. PoC: with the gateway's default the service did not notice a silent end within 15 s, with a keepalive set after about 5 s ([lab/087](../../../lab/087-service-without-security/README.md)). **The largest piece of work in the design** [E]. Passing today's wire through as TCP saves it, but then the gateway sees only who connects, not which op (PoC: so it is, [lab/088](../../../lab/088-own-wire-through/README.md)).
- **A request that turns into a tunnel leaves the rules behind.** After an accepted `Upgrade` the gateway passes bytes and sees no further request. In [GHSA-865q](https://github.com/agentgateway/agentgateway/security/advisories/GHSA-865q-jmwq-g7g3) (low, fixed in v1.8.0) it passed `Upgrade: h2c` on, so that a backend which wrongly accepted it could be sent any number of requests past the rules. Most servers refuse; the advisory lists those found to, gunicorn and uvicorn among them, **Python's own `http.server` and a server of our making not** [F]. v1.9.0 strips `h2c` and lets other upgrades through ([source](https://github.com/agentgateway/agentgateway/blob/v1.9.0/crates/agentgateway/src/proxy/httpproxy.rs)) [F]. So our services must accept no upgrade but on the ops that are tunnels, and each tunnel must be good for that one op alone [I]. ASM-132 probes it.
- **Programs that know no proxy**: `psql` needed help (082). `git` over `ssh` goes by `ProxyCommand`.
- **UDP** has been there since v1.9.0, released three days before this page: one route for a port, no policies on routes, and only the network rules to say who ([docs](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/udp-routes.md)) [F]. A sender's address is easier to forge there than with TCP [I]. Leave it out.
- **DNS**: sessions resolve nothing outside; the gateway does it for them. Programs that insist on resolving first fail [I].
- **Docker inside a session** needs the proxy told to its daemon, its builds and its containers, each by itself [I].

### 8. Rules as one generated file · likely, moderate

- **Changes are mostly safe**: applied about 0.3 s after writing without cutting others (081), the routing part under one lock ([source](https://github.com/agentgateway/agentgateway/blob/v1.9.0/crates/agentgateway/src/store/binds.rs)) [F]. What is under `config` needs a restart.
- **Who writes it** becomes the most powerful part after the gateway: whoever can change the file can change every right. Today no such part exists.
- **`$` in it is replaced** from the environment, in the whole file ([source](https://github.com/agentgateway/agentgateway/blob/v1.9.0/crates/agentgateway/src/types/local.rs)) [F]. A name that a plugin or project chose must never go in unescaped.
- **Two truths**: what a role may do stands in our settings and, translated, in the file. *Lessens it:* never edit by hand, make it anew as a whole, never patch it.

### 9. Operations · certain, mild

- **A refused call is hard to explain.** The log says that authorization refused, not which rule ([#4605](https://github.com/agentgateway/agentgateway/issues/4605), for MCP). A tracing tool exists and is "experimental" ([docs](https://agentgateway.dev/docs/standalone/latest/documentation/operations/trace-requests.md)) [F]. Our services name the caller and the op today.
- **Its log breaks SEC-87 as it comes**: a line for each request, with the path **and its query string** ([source](https://github.com/agentgateway/agentgateway/blob/v1.9.0/crates/agentgateway/src/proxy/httpproxy.rs)) [F]. Fields can be removed by a setting, **one more to hold** (ASM-134).
- **In return there is one place to look**: every call of the system in one log. Today there is none.

### 10. Speed and many networks · unlikely, mild

The maker measures 0.5 ms in the middle and 1.5 ms at the 99th percentile at 900 requests a second, its stand-in of a backend included ([benchmark](https://agentgateway.dev/blog/2026-08-13-benchmarking-agentgateway-vs-litellm-rust-mode.md)) [F, the maker's own]. Beside starting a job that is nothing. One container on 150 networks worked (lab/031); PoC: the gateway on 62 networks took 16 MiB and 0.33 ms for an op, and went on to 150 ([lab/090](../../../lab/090-many-networks/README.md)).

<a id="dependence"></a>
### 11. Security in another project's hands · certain, moderate

| | Found [F] |
|---|---|
| **Licence, home** | Apache-2.0; Linux Foundation since 2025, its [Agentic AI Foundation](https://aaif.io/blog/agentgateway-joins-aaif-as-an-open-gateway-for-agentic-ai-infrastructure) since June 2026 |
| **People** | Very active: 877 commits from 2 October to v1.9.0, **half of them (435) by one person**, of Solo.io |
| **Pace** | A minor version about every month since v1.4.0 (27 July); **each of these six has a section "Breaking changes"** |
| **Fixes** | All 18 advisories fixed in a new minor version; a patch for an older one: none found. Its notes "recommend all users to upgrade to the latest" |
| **Time from report to fix** | Not found, the advisories do not say |
| **Promise of stability, or how long a version is supported** | Not found |
| **Configuration format** | In motion: `binds` is deprecated, yet the tunnel mode for `CONNECT` exists only there ([#3204](https://github.com/agentgateway/agentgateway/issues/3204), open). Our PoC uses it |

**So we would have to follow every minor version, within days where an advisory concerns us, and each may change what our rules mean** [I, high]. v1.7.0 changed what a rule sees when a header comes twice. The probes of ASM-132, run against each new version before it goes in, are what makes this bearable.

*Against that*, what we keep up today is a handshake of our own making, about 240 lines on Python's TLS, with no review from outside that we know of, and a proxy of some 1,200 lines. Outsiders look for holes in agentgateway and find them. **Whether ours has none or nobody has looked is not known.**

<a id="not-covered"></a>
### 12. What the design does not cover

"All security mechanisms" it cannot be. Outside it stay: the wall of the container (Sysbox, capabilities); **the Docker broker**, whose socket the sandbox service holds and which is still the way to the host; the networks themselves, on which the identity rests and which the sandbox service has made; the way in for `run.sh` from the host, which no isolated network allows (**corrected by the PoC**: this page said that a secret is still needed there; a unix socket with a relay container needs none, [lab/093](../../../lab/093-from-the-host/README.md)); the web edge; secrets on disk; minting; `maxSessions` and who owns what.

## Against what we have

"Design" is by reading and page 10's experiments; the judgement is an estimate [E].

| Job | Today | In the design | |
|---|---|---|---|
| **Who calls** | A key for each caller; "not by address" is a requirement (SEC-103) | The network it comes from | **Simpler**: no service key, no tokens handed about. **Weaker**: no proof, coarser. SEC-97, SEC-99, SEC-101 to SEC-104, SVC-25 and SVC-29 to SVC-33 would be rewritten or go |
| **Who may call an op** | Each op names its callers, in the service, beside its code | A rule in the gateway | **Simpler to survey**, in one place. **Weaker** if the service's own list goes |
| **Reading along between containers** | Useless, all is encrypted (SEC-104) | Nobody else is on the network; the gateway sees all in the clear | **Equal** against neighbours, **weaker** against the gateway itself |
| **The runs' networks** | Up to seven for a run, several members on some | One for each container, two members | **Stronger and simpler**: no neighbours at all |
| **The way out** | Own networks with free internet; any local user reaches what an agent listens on (SEC-113) | Through the gateway alone | **Stronger**: a host can be refused, each call is logged, SEC-113's gap closes. **Costs** the programs that know no proxy |
| **Adding keys** | Credential proxy, asks for the entry with each request | Gateway, from a file, replaced within about a second | **Simpler**: most of 1,200 lines. **Stays**: minting, renewing, writing files |
| **Short-lived credentials** | GitHub's token is in the container | A placeholder; the gateway adds it (077) | **Stronger** |
| **A service down** | That service's jobs wait | Gateway down: all wait, runs close after 8 s | **Weaker**, until mended ([3](#outage)) |
| **Broker, container, secrets on disk** | | | **Stays** |

**Lines of code:** away go the handshake and most of the credential proxy, roughly 1,000 to 1,400. New are the generator of the rules, the probes, the handover and the services' HTTP side. **About even** [E, low]. The gain is one place to look and finer control of the way out, not less code.

<a id="recommendation"></a>
## Recommendation

**Sound for this project, if five things hold.** Inference, medium: the parts are shown or well documented; that the whole holds on the trusted side was shown since with stand-ins, not with a service of ours ([page 14](14-central-gateway-poc.md)).

| | Condition | Why |
|---|---|---|
| 1 | **Two instances of the gateway**, same image, one generator: one for the sessions, one for the trusted side. A session's calls into our services go through the first, which is joined to those services alone that a session may call | Gives back a wall between an agent and the driver's rights: [1](#defence-in-depth), 2, 4, 6. About one container more [E]. Between the sessions it gives none ([Istio's point](#against)) |
| 2 | **Each service keeps its list of callers for each op**, checked against the name that the gateway writes into the request | The list is there and beside the code. A wrong rule then opens nothing by itself. It does not help against a gateway taken over. Advised by OWASP, not demanded by NIST SP 800-204 ([both](#against)) |
| 3 | **The rules are generated whole and probed**: every caller against every op, before each change of the generator or of the gateway's version. All settings held by the same test, now nine: [the PoC's seven](14-central-gateway-poc.md#settings), `rp_filter`, the log | Nearly every trap under [1](#defence-in-depth) is silent |
| 4 | **Long-lived secrets never reach the gateway**: GitHub's App key, Google's signing key, refresh tokens | Limits what a takeover gives |
| 5 | **Runs outlast the gateway's absence**, for minutes | Else its first bad start ends all work |

**Order of work, if adopted:** sessions first (way out, keys, shared services), where the gain is greatest and page 10 has most of it shown. The trusted side after that, with the handshake kept until the probes have run for a while. Giving up the handshake is **the last step, and the only one that is hard to take back**.

*Trade-off:* conditions 1 and 2 bend "one central component" and "only application code" a little. Without them it is the simplest form and the one in which a single mistake costs everything. For one user on one machine that may be acceptable, but what runs there is hostile by our own model (SEC-08), and behind it lie the user's GitHub, Google and Claude.

**What would change this:** ASM-131 refuted (the second PoC refuted neither identity by network nor the handover, and did not try another's address); or an advisory of the kind "code run in the gateway by a request".

<a id="decisions"></a>
## Decisions for the user

All open. Beside the PoC's and page 13's recommendations: [the table on page 14](14-central-gateway-poc.md#decisions).

1. **One gateway or two?** Recommended: two, one for each side, against a takeover. The PoC's "two" are identical ones standing, against a crash. A third choice, one for each session: [page 13](13-zero-trust-for-agents.md#decisions).
2. **Do the services keep their list of callers** as a second line? Recommended: yes. It is a few lines of security code in each service, against the letter of "only application code". OWASP asks for it; NIST SP 800-204 holds it unnecessary where nothing can reach a service past the gateway. Our reason is the silent traps in the rules.
3. **Does the handshake go at once, or last?** Recommended: last. By what it should be replaced: [page 13](13-zero-trust-for-agents.md#departures).
4. **Ops over HTTP, or today's wire passed through?** HTTP gives rights for each op at the gateway and is the larger work. Passed through, the op's rights stay in the service.
5. **Will you follow a new agentgateway version about every month**, sooner for an advisory? If not, the design should not be adopted.
6. **May the gateway's log hold every request** (who, where, method, path without query)? It is the design's best side effect, and a record of all that a session does.

<a id="assumptions"></a>
## Assumptions

For a PoC engineer. **All six are still `untested`**; the second PoC, whose nine experiments are all `confirmed`, decided none of them and covers parts of two, [ASM-132 and ASM-133](14-central-gateway-poc.md#assumptions-touched). It covered: a service without security code behind the gateway with ops over HTTP by caller; our wire passed through as TCP; into a session, and the confused deputy; 60 networks that come and go; fail closed and a handover; the credential proxy's routes as rules; the way in from the host; the web edge; 079 on a real host (a virtual machine). Left out there, and here in [the table](../../assumptions.md):

| ID | In short | If refuted |
|---|---|---|
| **ASM-131** | With strict `rp_filter` no container passes for another by its address, over TCP or UDP | The network cannot be the identity; a secret or a certificate for each caller |
| **ASM-132** | Generated probes find every one of ten planted mistakes in the rules, and an upgrade that leads past them | Rules cannot be trusted alone; condition 2 becomes a must |
| **ASM-133** | The caller's name written by the gateway cannot be forged or hidden by the client | No cheap second line |
| **ASM-134** | The log can be set to hold no query, secret or body, and still says who was refused where | SEC-86 to SEC-89 would need the log off |
| **ASM-135** | One session's flood stops neither the gateway nor the other callers | Two instances become a must |
| **ASM-136** | A block of addresses used again carries no rights over | Blocks are never used again while the gateway runs |

**Confidence:** high on what the sources say and on the traps in the rules, which were read in documentation and code; high that an outage of over 8 s closes runs, by our requirements, not run; medium on how likely each problem is; low on the lines of code.

**Open questions:** how long agentgateway takes from a report to a fix; whether anybody else runs such a design; how our services' own streams behave through it: a stand-in's stream and tunnel lasted 20 minutes of silence (087).
