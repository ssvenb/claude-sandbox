**Feasibility:** open

# Tier 4: parts

Read 2027-01-01, in documentation and, where said, code; **agentgateway was also run** that day ([page 10](10-agentgateway-policy-point.md)). Orchestrators and web UIs are on [page 02](02-self-hosted.md#orchestrators-and-web-uis-a-part). Sources: the links and [sources.md](../sources.md).

**Could one replace a part? Yes, two.** **agentgateway** could take over how our credential proxy forwards, decides and adds keys. A ready **openconnect container** could be the AnyConnect half of the VPN outside the agent. For minting GitHub's tokens nothing is smaller than ours.

## A router that enforces a sandbox's permissions

What decides, from the [user's answers](../../existing-projects/findings/10-users-answers.md#open-internet): open internet is needed, so the router should open TLS **only for hosts it holds a key for, and pass the rest on unread**.

| | Rules by method and path | Knows the sandbox by | Adds keys · reads a token from a file | Opens chosen hosts only | Claude's login outside | Licence · state | Against it |
|---|---|---|---|---|---|---|---|
| **Ours, extended** ([ASM-76](../../assumptions.md)) | Has | Its key | Has · has | To write | **Has, renews it** | ours | `CONNECT` and a certificate authority are ours to get right |
| **[agentgateway](https://github.com/agentgateway/agentgateway)** (Linux Foundation) | Yes | Address, or a login on `CONNECT` | Yes · yes, watched ([docs](https://github.com/agentgateway/agentgateway/blob/main/schema/config.md)) | **[Yes](https://github.com/agentgateway/agentgateway/tree/main/examples/traffic-egress-proxy)** | Adds it from a file, shown [against a stand-in only](../../../lab/086-gateway-claude-login/README.md); does not renew | Apache-2.0 · v1.9.0, 2026-12-30 · 368 commits in December | Large; [18 advisories](https://github.com/agentgateway/agentgateway/security/advisories), one high; [open defaults](10-agentgateway-policy-point.md#defaults). Rules inside an opened tunnel do know the caller ([lab/077](../../../lab/077-gateway-egress/README.md)) |
| [Claw Patrol](https://github.com/denoland/clawpatrol) (Deno) | Yes, but allows what no rule names | WireGuard or Tailscale peer | Yes · yes | **Yes, by default** | **Yes, renews it** | MIT · v0.5.16, 2026-12-10 · 2 commits in December; ["alpha"](https://deno.com/blog/clawpatrol) | [Plain HTTP goes round its rules](https://github.com/denoland/clawpatrol/issues/873); a tunnel for each container |
| [OneCLI](https://github.com/onecli/onecli) | Yes, by service | Session token | Yes, **mints GitHub App tokens** · no | Only if the client asks | Yes, renews it | Apache-2.0 · v3.6.1, 2026-12-31 | Opens everything else; a second vault, with PostgreSQL. Hosted: [$0, $20, $90](https://onecli.sh/pricing) |
| [Infisical Agent Vault](https://infisical.com/docs/documentation/platform/agent-vault/overview) | Yes | Session token | Yes · no, by API | **No, opens all** | Not found | Open core; [its docs](https://infisical.com/docs/self-hosting/ee) and its licence differ on self-hosting | A whole platform. Hosted: [$1 for 10,000 requests](https://infisical.com/pricing) |
| [iron-proxy](https://github.com/paradigmxyz/iron-proxy) | Yes | One proxy each, or a control plane of ours | Yes · yes | **No**: all or none; a [change](https://github.com/paradigmxyz/iron-proxy/pull/296) waits since October | In part | Apache-2.0 · v0.69.0, 2026-12-31 | Every host is opened under open internet |
| [cdalar/sandbox-proxy](https://github.com/cdalar/sandbox-proxy) | No, by repository | Address, token | Yes · yes, each request | **Yes** | No | Apache-2.0 · three weeks old, one author | No wildcard host. **Good to read and borrow from** |

**Others, and why not:** [mitmproxy](https://docs.mitmproxy.org/stable/concepts/options/) (can pass hosts on unread, but all logic stays ours) · [Smokescreen](https://github.com/stripe/smokescreen), [httpjail](https://github.com/coder/httpjail), [pipelock](https://github.com/pipelab-org/pipelock) (rules, no keys) · [wardgate](https://github.com/wardgate/wardgate), [Latchkey](https://github.com/imbue-ai/latchkey) (not for `git`) ·
[Gondolin](https://github.com/earendil-works/gondolin) (only with its own VM) · [Agent Router](https://github.com/theagentrouter/agent-router), once Envoy AI Gateway (models only) · Pomerium, [Teleport](https://github.com/gravitational/teleport), [Octelium](https://github.com/octelium/octelium) (access the other way round, or too big) · [Aembit](https://aembit.io/pricing/), Cloudflare (hosted) ·
[Anthropic's own Agent Proxy](https://code.claude.com/docs/en/self-hosted-agent-proxy) (Team or Enterprise, asks Anthropic about each request).

**What no candidate takes off us** (inference, high): who a run is and what its role may do, the minting for each role (OneCLI in part), Google's impersonation, the authority's certificate in the image, hosts that do not speak HTTP.

**Tried on 2027-01-01: ASM-117 is `inconclusive`, for one clause** ([lab/077](../../../lab/077-gateway-egress/README.md)). On the real GitHub one session pushed its branch and opened a pull request with a placeholder alone, the other was refused at the gateway; a replaced token file counted after about 1.1 s; other hosts passed unread; `npm install` worked. Not shown: that Claude Code answers a prompt through it, which needs a real login. The user chose to leave that open.
The limit to one repository covers git and REST, **not GraphQL**: there only the token limits.

**Recommendation, for option B, not decided: build on agentgateway rather than write the code for `CONNECT` and certificates**, the riskiest of step 2, once the open clause is shown. Until then extending ours stays the default. Minting, by role and repository, stays ours either way. Under OpenShell or Docker Sandboxes their own proxies do it.

**As the one policy point of the design with containers on three levels**, which the user asked about: [page 10](10-agentgateway-policy-point.md); for all internal traffic too: [page 11](11-central-gateway-design.md).

## Tokens of GitHub Apps

Ours signs one request and renews every 40 minutes, by role. [octo-sts](https://github.com/octo-sts/app) needs an identity issuer and keeps the roles in each repository; plugins for [Vault](https://github.com/martinbaillie/vault-plugin-secrets-github) and [OpenBao](https://github.com/rknightion/openbao-plugin-secrets-github) have named permission sets, our roles, but bring a vault;
[OctoBroker](https://github.com/openabdev/octobroker) gives the token to git in the container; [ghtkn](https://github.com/suzuki-shunsuke/ghtkn) acts as the user. **Keep ours.**

## Private networks for chosen sandboxes

- **[wazum/openconnect-proxy](https://github.com/wazum/openconnect-proxy)**: openconnect with an HTTP and a SOCKS proxy in one container, AnyConnect included; GPL-3.0, v2.2.0 of 2026-12-28, one author. It is what [page 18](../../existing-projects/findings/18-vpn-per-credential.md) describes; `ocproxy`, named on [page 08](../../existing-projects/findings/08-vpn-upstream.md), has had no push since 2021. It wants `NET_ADMIN` and its ports have no login that we found.
- **[gluetun](https://github.com/passteque/gluetun)**, **[wireproxy](https://github.com/windtf/wireproxy)**: WireGuard and OpenVPN, neither NetBird nor AnyConnect.
- **Tailscale, [OpenZiti](https://github.com/openziti/ziti), [Pangolin](https://github.com/fosrl/pangolin), [Twingate](https://www.twingate.com/pricing)**: need a part of theirs inside the other network, which an AnyConnect network of somebody else's does not allow (inference, high).
- NetBird's own client stays the way for NetBird. **Use the first as a model or as it is when step 5 is built;** no PoC of its own.

## Gateways for models, MCP, Docker's socket

- **Models:** [LiteLLM](https://docs.litellm.ai/docs/tutorials/claude_code_max_subscription), [Bifrost](https://docs.getbifrost.ai/cli-agents/claude-code), [Aperture](https://tailscale.com/docs/aperture/how-to/use-claude-code) and Portkey let a Claude plan's login **pass through**, so it lies in the agent's container: worse than ours. Relays that share plans are [against the terms](01-managed.md#terms).
- **MCP:** we have no such part. Docker's [MCP Gateway](https://github.com/docker/mcp-gateway) is archived; [ContextForge](https://github.com/IBM/mcp-context-forge) lives.
- **Docker's socket:** [Sockguard](https://github.com/CodesWhat/sockguard) checks the body of a create request and keeps clients' containers apart, but is one person's nine months; [wollomatic's](https://github.com/wollomatic/socket-proxy) had a critical hole in its bind mount check in August. Worth reading, not a wall before an agent. Our broker's typed operations are stricter than any filter.

**Confidence:** high on licences, releases and the open issues; high that agentgateway mixes opened and unread hosts, which was run; medium on its fit, with Claude's real login open; low on the "others" beyond one reason each.
