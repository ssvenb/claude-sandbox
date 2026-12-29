**Feasibility:** no assumptions

# Sources

All accessed 2026-12-29. OpenShell's files are read at v0.1.14 (`7cccb5afd881b06427c0aa0f053f8e429befd348`), so `docs/…` below means
`https://github.com/ai-openshell/openshell/blob/v0.1.14/docs/…`. Stars, issues and commits are GitHub's API on that day; commits of the last month are since 2026-11-29.

## OpenShell

| Name | Source |
|---|---|
| os-repo | https://github.com/ai-openshell/openshell (README, releases, API); `https://github.com/NVIDIA/OpenShell` redirects there |
| os-desktop | https://github.com/ai-openshell/desktop at `94d6a576a1b0af5262866ca2f846b15891d02642` |
| os-docker | `crates/openshell-driver-docker/README.md` of os-desktop |
| os-docker-src | `crates/openshell-driver-docker/src/lib.rs` of os-desktop: `DockerSandboxDriverConfig`, `docker_supervisor_host_config`, line 1156 `gateway_manages_lifecycle: true` |
| os-arch | `docs/about/architecture.mdx`, published at https://docs.nvidia.com/openshell/latest/about/architecture |
| os-matrix | `docs/about/support-matrix.mdx` |
| os-security | `docs/security/best-practices.mdx` |
| os-rules | `docs/how-it-works/policies/network-rules.mdx`, `docs/how-it-works/policies/schema.mdx` |
| os-providers | `docs/how-it-works/providers/overview.mdx` |
| os-profiles | `docs/how-it-works/providers/profiles.mdx`, `providers/github-app.yaml` |
| os-google | `docs/how-it-works/providers/google.mdx` |
| os-minter | `crates/openshell-credential-issuer/src/refresh/minter.rs`; the strategies in `proto/openshell.proto`, lines 2686 to 2696 |
| os-sandboxes | `docs/how-it-works/sandboxes/overview.mdx` |
| os-runtimes | `docs/how-it-works/sandboxes/runtimes.mdx` |
| os-child | `docs/how-it-works/sandboxes/child-sandboxes.mdx` |
| os-gw | `docs/how-it-works/gateways/overview.mdx`, `docs/how-it-works/gateways/authentication.mdx` |
| os-config | `docs/how-it-works/gateways/configuration.mdx` |
| os-container | `docs/how-it-works/gateways/container-deployment.mdx`; `install.sh`, from line 1131 |
| os-ext, os-mw, os-drivers | `docs/extensibility/overview.mdx`, `docs/extensibility/supervisor-middleware/index.mdx`, `docs/extensibility/drivers.mdx` |
| os-driver-proto | `proto/compute_driver.proto` |
| os-shutdown | `crates/openshell-server/src/compute/mod.rs`, from line 4691 (`cleanup_on_shutdown`); `proto/compute_driver.proto`, lines 121 to 123 |
| os-recovery | os-arch; `crates/openshell-sandbox-backend/src/boundary_protocol.rs`, line 593 (30 s) |
| os-010 | `docs/upgrade/0-1-0.mdx` |
| os-maint | `MAINTAINERS.md` |
| os-adv | https://github.com/ai-openshell/openshell/security/advisories: GHSA-g344-x5pr-jph6, GHSA-3wpq-8cfx-pc7f, GHSA-ph5m-9489-x9qm, GHSA-94c7-w546-2p4f, GHSA-rh98-cmrc-mr4w |
| os-4910, os-6945 | https://github.com/ai-openshell/openshell/issues/4910, https://github.com/ai-openshell/openshell/issues/6945 (users' reports, both still to be triaged) |
| os-4970, os-5897 | https://github.com/ai-openshell/openshell/issues/4970, https://github.com/ai-openshell/openshell/issues/5897 |
| os-3331, os-2192 | https://github.com/ai-openshell/openshell/issues/3331, https://github.com/ai-openshell/openshell/issues/2192 |
| cncf | https://www.cncf.io/blog/2026/11/10/welcoming-openshell-to-the-cncf-open-governance-to-secure-agentic-ai/ |

## The others

| Name | Source |
|---|---|
| Docker Sandboxes | https://docs.docker.com/sandboxes/security/, https://docs.docker.com/sandboxes/architecture/, https://docs.docker.com/sandboxes/credentials/injection/, https://docs.docker.com/sandboxes/security/defaults/, https://docs.docker.com/sandboxes-cli/install/, https://docs.docker.com/sandboxes-cli/configuration/credentials/, https://github.com/docker/sbx-releases |
| agent-sandbox (SIG) | https://github.com/kubernetes-sigs/agent-sandbox at `8aa38cb`: README, `docs/scope-and-layering.md` |
| Agent Substrate | https://github.com/agent-substrate/substrate at `e25999d9`: README, `docs/guides/egress-credential-injection.md`, `docs/guides/operator-install.md` |
| Coder | https://github.com/coder/coder at `8da14c7`: `docs/ai-governance/control/agent-firewall/index.md`, `docs/ai-governance/control/sandbox-agents.md` |
| agentcage | https://github.com/agentcage/agentcage at `1ca4ffe`: README, `docs/explain/security-model.md`, `docs/reference/policy-api.md`, `docs/get-started/install.md` |
| mattolson/agent-sandbox | https://github.com/mattolson/agent-sandbox at `ea9d9ed`: README, `docs/policy/schema.md`, `docs/secrets.md` |
| nono | https://github.com/nolabs-ai/nono at `d51bd46`: README, `docs/cli/features/credential-injection.mdx`, `docs/cli/internals/security-model.mdx` |
| Netclode | https://github.com/angristan/netclode at `cf1a0e5`: README, `docs/secret-proxy.md`; no licence file |
| iron | https://github.com/ironsh/iron-proxy at `a6e4d22`: README, `iron-proxy.example.yaml`, `internal/transform/gcpauth/tokensource.go`, `internal/transform/secrets/secrets.go` (Basic authentication); its advisories GHSA-wr9r-h2x5-jqjc, GHSA-vfgh-6jv3-4348 |
| vault | https://github.com/Infisical/agent-vault at `d88065e`: README |
| clawker | https://github.com/schmitthub/clawker at `4bab995`: README |
| srt | https://github.com/anthropic-experimental/sandbox-runtime at `47408b1`: README |

## Our side

The repository at `e11ef753`: `spec/`, `src/broker`, `src/services/*/spec`, `src/interfaces/*/spec`, `plugins/*`, `drivers/web/proxy.py`, `drivers/web/front.py`.
