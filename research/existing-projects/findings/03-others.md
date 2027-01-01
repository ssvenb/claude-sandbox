**Feasibility:** no assumptions

# The other candidates

State of 2026-12-29, [corrected on 2027-01-01](#corrected), from the repositories and documentation in [sources.md](../sources.md). **None replaces our stack**, on today's
architecture or on the simpler target. One, `iron-proxy`, fits as a part.

## Main points

| | Isolation | Credentials outside, rules | GitHub App · Google federation | Trusted code per run · containers beside it | Fits today's / simpler target |
|---|---|---|---|---|---|
| **Docker Sandboxes** | microVM, `sudo` and Docker inside | Proxy on the host adds keys; rules by destination | Not found · not found (Google by API key) | MCP servers on the host · not found | Neither: closed source, needs an account |
| **kubernetes-sigs/agent-sandbox** | Whatever the cluster's runtime gives | Leaves both to other layers, and says so | No · no | A pod may have several containers | Neither: needs Kubernetes |
| **Agent Substrate** | gVisor or microVM | Egress gateway adds credentials, deny by default | Not found · yes, by token exchange | Credential providers of one's own · not found | Neither: needs Kubernetes 1.36 |
| **Coder** | Whatever the template builds | By other parts; its own Agent Firewall is being phased out and needs a Premium licence | Not examined | Templates can define several containers | Neither: a platform of its own beside ours |
| **agentcage** | Rootless Podman or VM | Placeholders and allowlist by **host** only | Not found · not found | WebAssembly inspectors · no | Neither: Podman, no path rules |
| **mattolson/agent-sandbox** | Docker, firewall set inside the container | Proxy with method and path rules, keys from files | Not found · not found | No · no | Neither: a tool for a terminal or an editor |
| **nono** | Landlock on a process, no container needed | Phantom tokens, method and path rules, credential from a command of one's own | By such a command (inference) | Commands on the host | Neither as a whole; its supervisor runs beside the agent as the same user, where our agent may be root |
| **Netclode** | Kata microVM on k3s | Placeholders replaced by a proxy | GitHub App yes · not found | No | Neither, but the closest whole product |
| **iron-proxy** | None: a proxy alone | Placeholders; host, method and path rules, deny by default | By a token file we write · yes, with impersonation | Not its subject | **Both, as a part** |

## Licence, maturity, needs

| | Licence | Created · last release | Commits in the last month | Open issues | Needs of the host |
|---|---|---|---|---|---|
| OpenShell | Apache-2.0 | 2026-02 · v0.1.14, 2026-12-22 | ~246 | 604 | Docker 28, Linux 6.2 |
| Docker Sandboxes | proprietary | 2026-03 · v0.57.0, 2026-12-16 | not public | 375 | KVM, Ubuntu 24.04 or later, Docker sign-in |
| agent-sandbox (SIG) | Apache-2.0 | 2025-08 · v1.0.15, 2026-12-17 | ~135 | 146 | Kubernetes 1.25 or later |
| Agent Substrate | Apache-2.0 | 2026-05 · v1.1.0, 2026-12-15 | ~220 | 781 | Kubernetes 1.36 or later |
| Coder | AGPL-3.0, parts Premium | 2021-12 · v2.40.4, 2026-12-23 | ~729 | 338 | a server; Docker or a cloud |
| agentcage | MIT | 2026-02 · v0.55.1, 2026-12-27 | ~19 | 30 | rootless Podman 4.4, systemd |
| mattolson/agent-sandbox | MIT | 2026-01 · v0.17.1, 2026-09-07 | 0 | 15 | Docker |
| nono | Apache-2.0 | 2026-01 · v0.84.0, 2026-12-16 | ~53 | 295 | Landlock |
| Netclode | none stated | 2026-01 · no release | 0 | 4 | k3s, Kata, S3, Tailscale |
| iron-proxy | Apache-2.0 | 2026-04 · v0.66.1, 2026-12-27 | ~27 | 7 | nothing |

"Not found" means the pages and code we searched do not name it, not that it is impossible. Netclode without a licence may not be reused.

<a id="corrected"></a>
## Corrected on 2027-01-01

Found by the [survey of the whole market](../../alternatives/index.md), which also covers the hosted services left out here. The tables above and the section below are as they were on 2026-12-29.

- **iron-proxy** is now at [paradigmxyz/iron-proxy](https://github.com/paradigmxyz/iron-proxy), v0.69.0 of 2026-12-31, licence unchanged. **It cannot pass single hosts on unread**: it opens TLS for all or for none ([#296](https://github.com/paradigmxyz/iron-proxy/pull/296), open). With open internet it would read everything, so "fits as a part" holds only where that is accepted, or where only the hosts with a key are sent to it. [Others that can](../../alternatives/findings/04-parts.md).
- **Docker Sandboxes:** still closed and with a sign-in, but free on one's own machine, for commercial work too, and it has a cloud now. By its documentation it keeps Claude's login outside the sandbox (ASM-113) and takes tokens from a command on the host. [Looked at again](../../alternatives/findings/03-foundations.md#docker-sandboxes): worth a PoC.
- **Infisical Agent Vault:** the abandoned program has a successor inside Infisical's platform, which can be self-hosted; its docs and its licence differ on the terms.
- **Netclode** still has no licence and has stood still since August. **nono** had a hole in its network policy ([advisory](https://github.com/nolabs-ai/nono/security/advisories) GHSA-vwvh-p2j9-535r, fixed in 0.83.0).

## Why iron-proxy stands out

One program with one settings file, between a container and the internet ([iron]). **Facts:**

- Denies by default; rules by host, port, method and path; a warn mode that only logs, to learn what a project needs.
- Swaps placeholder for secret, also inside Basic authentication, which git uses over HTTPS.
- Reads a secret from a **file** and reads it again after a set time. Our credentials service writes such files already (CRED-02, CRED-06), so
  GitHub App tokens would need nothing from it.
- Its Google source takes an `external_account` credential and impersonates a service account: the shape our own identity needs.

**Against it:** eight months old, nearly all by one person, 2 advisories (MCP and PostgreSQL rules). It decrypts TLS, so every program in the container must
trust its authority. It has no login of its own for clients, so a run needs one of its own on that run's network. Its README routes
traffic by DNS and calls that easy to bypass; a network without another way out closes that.

## Others that turned up

- **Infisical Agent Vault**: a credential proxy. Its own README says not to use the open-source version any more ([vault]).
- **Clawker**: Docker containers with an outside firewall (eBPF, Envoy). The agent's login stays inside its container, so it is weaker than ours on SEC-09 ([clawker]).
- **Anthropic sandbox-runtime**: sandboxes a command or a process, not a container; "beta research preview" ([srt]).
- **Left out unread**: hosted-only services, since nothing of ours may depend on them (now in [alternatives](../../alternatives/findings/01-managed.md)); tools with a handful of stars and one author; plain VM or
  container runtimes (gVisor, Kata, Firecracker), which would replace Sysbox at most and bring no credentials or rules: [microvm](../../microvm/index.md) looks at them.

**Confidence:** high on licence, needs and dates; medium on "not found".
