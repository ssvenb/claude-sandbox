**Feasibility:** open

# Tier 3: foundations to rebuild on

Read 2027-01-01. OpenShell is in [existing-projects](../../existing-projects/index.md) and only its news is here, as with the others of its [page 03](../../existing-projects/findings/03-others.md). Sources: the links and [sources.md](../sources.md).

**Could one replace the whole? No, by nature:** sessions, roles, steering, UI, VPN and the minting of tokens stay ours. **A part: yes, the wall, Docker and the adding of keys.** The strongest on one's own machine is **Docker Sandboxes**, which costs nothing there; **smolvm** is the strongest open one.

## On one's own machine, without Kubernetes

| | Wall | Keys outside | Rules | Docker inside | Licence · last release | Against it |
|---|---|---|---|---|---|---|
| **[Docker Sandboxes](https://docs.docker.com/sandboxes/)** | microVM, KVM | **Yes, Claude's login and a [host command](https://docs.docker.com/sandboxes-cli/configuration/credentials/secret-sources/) too** | Destination only | **Yes, an engine for each** | Proprietary, [local use free, commercial too](https://docs.docker.com/sandboxes/faq/) · v0.57.0, 2026-12-16 | Closed; Docker sign-in; nothing to mend ourselves |
| **[smolvm](https://github.com/smol-machines/smolvm)** | microVM, libkrun | **Yes**, a [file read anew for each request](https://github.com/smol-machines/smolvm/blob/main/docs/credential-substitution.md) | Host; method for keys | [Yes](https://github.com/smol-machines/smolvm/blob/main/docs/docker-in-machine/README.md) | Apache-2.0 · v1.47.5, 2027-01-01 | **[113 advisories](https://github.com/smol-machines/smolvm/security/advisories), 6 critical and 44 high**, among the critical ones a guest's root writing host files as root (fixed in 1.36.0) and commands from the network by an API without a sign-in (1.38.0); in effect one author; to hosts with a key "HTTP/1.1 only", no WebSocket, no `br` or `zstd` |
| [microsandbox](https://github.com/superradcompany/microsandbox) | microVM | [Yes](https://docs.microsandbox.dev/sandboxes/secrets.md), values pushed by us | Destination, port | [Yes](https://docs.microsandbox.dev/how-to/docker/docker-in-sandbox.md) | Apache-2.0, "beta" · v0.8.7, 2026-12-19 | 17 advisories, 2 critical and 8 high; breaking changes announced |
| **[SlicerVM](https://docs.slicervm.com/proxy/secret-injection/)** | Firecracker | **The most: logins of Claude Code and Codex, GitHub App tokens minted by it** | **[Host, path, method](https://docs.slicervm.com/proxy/overview/), deny by default** | Yes | Commercial, [$25 a month](https://slicervm.com/pricing/), $250 a server for shared use | Closed, small vendor; [its licence](https://slicervm.com/eula/) bars a "developer platform" on the cheap plan, and every user of ours would need one (inference) |
| [OpenSandbox](https://github.com/opensandbox-group/OpenSandbox) | Container or Kata | Yes, [host, method, path](https://github.com/opensandbox-group/OpenSandbox/blob/main/docs/guides/credential-vault.md) | Yes | **[Refused](https://github.com/opensandbox-group/OpenSandbox/pull/2712) without Kubernetes** | Apache-2.0 · 1.3.2, 2026-12-30 | Fails on Docker |
| [E2B Embed](https://github.com/e2b-dev/runtime/blob/main/embed/README.md) | Firecracker | **No**: ["does not include secrets"](https://e2b.dev/resources/introducing-e2b-embed), though its README says "every feature" | Host | Yes | Apache-2.0 | Fails on keys |
| [BoxLite](https://github.com/boxlite-ai/boxlite), [CubeSandbox](https://github.com/TencentCloud/CubeSandbox), [coop](https://github.com/trailofbits/coop) | microVM | Yes; yes; model keys only | Host; host, method, path; fixed | Not found; not found; yes | Apache-2.0 | Telemetry on by default, 13 advisories, 5 critical; root and an XFS volume; a terminal tool |

**Plain walls without keys or rules** (Firecracker, gVisor, Kata, libkrun, Incus; Apple's is for macOS) would replace Sysbox at most: looked at in [microvm](../../microvm/index.md). Arrakis sleeps since June 2025. **Daytona is no longer open**: [closed source since 2026-06-11](https://www.daytona.com/blog/updates/daytona-is-going-closed-source), its repository archived.

<a id="docker-sandboxes"></a>
## Docker Sandboxes, looked at again

The earlier verdict was "neither: closed source, needs an account". Both still hold. **New, or not seen then:**

- **Claude's subscription works** by [`/login` inside](https://docs.docker.com/sandboxes/get-started/); Docker's pages speak of "your stored Claude OAuth login without exposing the token inside the sandbox" ([its page on Claude Code](https://github.com/docker/docs/blob/5103ce13ce3cd0bf242f0bc278d2fe2f50e21e60/content/manuals/sandboxes-cli/agents/claude-code.md)). That this holds for the login by `/login` in general is our reading, not its words: ASM-113. Copilot's token is a [named secret](https://docs.docker.com/sandboxes-cli/configuration/credentials/secret-sources/).
- **Our minted tokens fit:** `sbx secret set github --command '…'` runs a program of ours on the host, each time if asked (`--refresh on-demand`); the sandbox sees a placeholder.
- **Open internet** is a preset, `allow-all` ([settings](https://github.com/docker/docs/blob/5103ce13ce3cd0bf242f0bc278d2fe2f50e21e60/content/manuals/sandboxes-cli/configuration/settings.md)). Rules by method and path are not there: what a token may do is then GitHub's to limit, by the App's permissions, as now.
- **[Remote Control](https://docs.docker.com/sandboxes-cli/agents/claude-code/#remote-control)** works in it, its keys staying on the host: Anthropic's web UI over sandboxes on our machine, with nothing of ours in between.
- **Others' experience**: Scion runs agents in it as an experiment; its authors' [six notes](09-scion.md#sbx), from a Mac, matter for ASM-113 and ASM-114, above all that a read-only folder inside a writable one does not hold against root in the VM.
- **ICMP is blocked, UDP experimental** ([troubleshooting](https://github.com/docker/docs/blob/5103ce13ce3cd0bf242f0bc278d2fe2f50e21e60/content/manuals/sandboxes-cli/troubleshooting.md)), so a VPN client does not belong inside; whether a host's VPN route can be given to one sandbox alone is ASM-115.

**Against OpenShell** (inference, medium): Docker inside, open internet and Claude's login, each of which took work or is still open with OpenShell, come with it. In return it is closed, it has no rules by path, and our user would have `/dev/kvm` and its daemon on the **host**, where OpenShell's gateway is a container.
**Since the [user's answers](08-users-answers.md)** closed source and the sign-in are accepted, the sandbox goes to nobody else for now, and the VPN is a wish: what is left against it is the host's KVM and the rules by path.
It cannot be shipped with ours as part of it unless Docker agrees: the [agreement](https://www.docker.com/legal/docker-subscription-service-agreement/) speaks of redistributing images alone, and lets Docker limit the number of sandboxes at once. **So the same PoC that OpenShell went through is worth its while here before more is built on either.**

## Hosted

Point 7, one's own machine, is lost with all. The month's price under our profile is on [page 05](05-costs.md#hosted-sandboxes).

| | Keys outside | Private network | Docker | For us |
|---|---|---|---|---|
| **[exe.dev](https://exe.dev/docs.md)** | [GitHub App](https://exe.dev/docs/integrations-github.md), [headers](https://exe.dev/docs/integrations-http-proxy.md), [Claude's plan](https://exe.dev/docs/integrations-llm.md) (but see the [terms](01-managed.md#terms)) | [Tunnel to chosen services](https://exe.dev/docs/integrations-external-connections.md), Tailscale | Yes | **The closest hosted one**, flat price |
| [Daytona](https://www.daytona.io/docs/en/secrets.md) | Yes | **[NetBird](https://www.daytona.io/docs/en/vpn-connections.md)**, OpenVPN, Tailscale, Twingate | Yes | The only one that names NetBird; open internet only [after a $500 top-up](https://www.daytona.io/docs/en/limits.md) |
| [Fly Sprites](https://docs.fly.io/sprites/concepts/connectors.md) | Yes, with paths; [no Claude plan](https://docs.fly.io/sprites/concepts/claude-linked-billing.md) | Fly's own | Yes | Persistent, sleeps when idle; one region |
| [Vercel](https://vercel.com/docs/sandbox/concepts/firewall) | Yes, path and method | VPN clients run | Yes | Strong, dear at our size |
| [Northflank](https://northflank.com/product/sandboxes) | Yes | Tailscale; own cloud without a sales call | Yes | Cheapest with reserved CPU |
| [E2B](https://docs.e2b.dev/secrets/inject.md), [Modal](https://modal.com/docs/guide/sandbox-networking), [Cloudflare](https://developers.cloudflare.com/containers/guides/outbound-traffic/), [Docker's cloud](https://docs.docker.com/sandboxes/local-and-cloud/), [Azure](https://sandboxes.azure.com/docs/sandboxes/) | Yes; Cloudflare by code of ours | Twingate; not found; not found; not found; VNet | Yes; not confirmed; for an old SDK; yes; not found | Nothing that sets them apart for one user |
| [AWS AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/bedrock-agentcore-limits.html), [Lambda MicroVMs](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html) | In part | VPC | Not found | End after 8 hours |
| [Morph](https://cloud.morph.so/web/pricing), [Together](https://www.together.ai/pricing), [microsandbox's cloud](https://microsandbox.dev/pricing), [Beam](https://www.beam.cloud/pricing), [Upstash](https://upstash.com/pricing/box), [Prime](https://docs.primeintellect.ai/sandboxes/overview), [Freestyle](https://www.freestyle.sh/pricing), [Superserve](https://www.superserve.ai/pricing), [Railway](https://railway.com/pricing) | Not examined | Not examined | Not examined | By price only |

**Gone:** [Runloop](https://docs.runloop.ai/docs/transitions/overview) closed; [Blaxel](https://docs.blaxel.ai/Sandboxes/Overview.md) is Baseten Sandboxes now.

**Recommendation:** nothing hosted as a foundation. One would pay for compute one has, give up "on one's own machine", and still write the same things.

## News of those known, since 2026-12-29

- **OpenShell:** v0.1.15 stays the latest. Its `install.sh` [now installs v0.1.12 by default](https://github.com/ai-openshell/openshell/releases/tag/v0.1.15), which is **older than the fix (0.1.13) of two critical ways round its policies** ([advisories](https://github.com/ai-openshell/openshell/security/advisories): GHSA-g344-x5pr-jph6, GHSA-3wpq-8cfx-pc7f). Whoever tries it must set `OPENSHELL_VERSION`.
- **nono:** [GHSA-vwvh-p2j9-535r](https://github.com/nolabs-ai/nono/security/advisories), high, a way round its network policy, fixed in 0.83.0.
- kubernetes-sigs/agent-sandbox, Agent Substrate, agentcage: no release, no new licence.

<a id="assumptions"></a>
## Assumptions

ASM-113, ASM-114 and ASM-115 on Docker Sandboxes, in that order; **the first that fails ends it**. ASM-116 on smolvm, for when 113 fails. Its advisories weigh against it as a wall: read them first, and microsandbox, with far fewer, is the next to look at, though we would have to push each new token to it. All need a machine with KVM, so not our own sandboxes, as with OpenShell.

**Confidence:** high on licences, releases, prices and quoted refusals; medium on how Docker Sandboxes would fit, read in its documentation alone, its code being closed.
