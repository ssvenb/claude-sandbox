**Feasibility:** no assumptions

# Sources

All accessed 2026-12-29, those under [Follow-up](#follow-up) on 2026-12-30. OpenShell's files are read at v0.1.14 (`7cccb5afd881b06427c0aa0f053f8e429befd348`), so `docs/…` below means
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

<a id="follow-up"></a>
## Follow-up of 2026-12-30

OpenShell's paths are at v0.1.14 as above, the driver's at `94d6a576` of os-desktop. v0.1.15 came out on 2026-12-30; its release notes name nothing that changes these findings.

| Name | Source |
|---|---|
| os-ws | `docs/how-it-works/workspaces.mdx` |
| os-proto | `proto/openshell.proto`, the `authorization` option of each call (`CreateSandbox`, `ExecSandbox`: scope `sandbox:write`, workspace role `user`) |
| os-routes | `crates/openshell-gateway-interceptors/src/routes.rs`, `INTERCEPTABLE_METHODS`; `docs/extensibility/gateway-interceptors.mdx` |
| os-sbx-methods | `crates/openshell-server/src/auth/sandbox_methods.rs` |
| os-mcp | `docs/how-it-works/sandboxes/mcp-tools.mdx` |
| os-driver-main | `crates/openshell-driver-docker/src/main.rs` of os-desktop; `crates/openshell-core/src/external_driver_socket.rs` (`SameUidUnixIncoming`) |
| os-schema | `docs/how-it-works/policies/schema.mdx` |
| os-upstream | `crates/openshell-supervisor-network/src/upstream_proxy.rs`, its head comment |
| os-upstream-tcp | `crates/openshell-supervisor-network/src/proxy.rs`, `dial_transparent_upstream` |
| os-vm | `crates/openshell-driver-vm/README.md` of os-desktop |
| os-5197, os-5380, os-5796, os-6524 | https://github.com/ai-openshell/openshell/issues/5197, https://github.com/ai-openshell/openshell/issues/5380, https://github.com/ai-openshell/openshell/issues/5796, https://github.com/ai-openshell/openshell/issues/6524 |
| os-5937 | https://github.com/ai-openshell/openshell/pull/5937 |
| moby-hijack, moby-conn, moby-ports | https://github.com/moby/moby/blob/master/client/hijack.go, https://github.com/docker/go-connections/blob/main/sockets/sockets.go, https://github.com/moby/moby/blob/master/daemon/libnetwork/portallocator/portallocator_linux.go |
| os-process | `crates/openshell-sandbox/src/process.rs`, `PROXY_ENV_VARS` and `strip_proxy_env`; `crates/openshell-sandbox/src/boundary_exec.rs`, line 213 |
| buildkit, buildkit-sync | https://github.com/moby/buildkit (README), https://github.com/moby/buildkit/blob/master/session/filesync/filesync.go ("sending files from client") |
| compose-readme | https://github.com/docker/compose/blob/main/README.md (installed into `~/.docker/cli-plugins`) |
| k8s-pods | https://kubernetes.io/docs/concepts/workloads/pods/ ("shares the network namespace") |
| docker-dproxy, docker-cproxy | https://docs.docker.com/engine/daemon/proxy/, https://docs.docker.com/engine/cli/proxy/ |
| sysbox-storage, sysbox-dind | https://github.com/nestybox/sysbox/blob/master/docs/user-guide/storage.md, https://github.com/nestybox/sysbox/blob/master/docs/user-guide/dind.md; last release v0.7.2 (2026-11-23), Apache-2.0, 228 open issues and pull requests |
| gitlab-dind | https://docs.gitlab.com/ci/docker/docker_in_docker/ |
| tc-config, tc-dind | https://java.testcontainers.org/features/configuration/, https://java.testcontainers.org/supported_docker_environment/continuous_integration/dind_patterns/ (read from the repository's `docs/`) |
| tc-cloud | https://testcontainers.com/cloud/docs/ |
| dsbx-arch, dsbx-iso | https://docs.docker.com/sandboxes/architecture/, https://docs.docker.com/sandboxes/security/isolation/ |
| ocproxy | https://github.com/cernekee/ocproxy; last change 2021-11-05, no release, 26 open issues and pull requests |
| netbird-faas, netbird-6812 | https://docs.netbird.io/use-cases/cloud/netbird-on-faas, https://github.com/netbirdio/netbird/pull/6812; last release v0.86.1 (2026-12-28), 817 open issues and pull requests |
| os-3856 | https://github.com/ai-openshell/openshell/issues/3856, comments up to 2026-12-28 |
| os-hosts | `crates/openshell-policy/src/lib.rs`, `TldWildcard` and `InvalidHostWildcard`, at v0.1.14 and v0.1.15 |
| os-dns | `crates/openshell-supervisor-network/src/policy_dns/mod.rs`, line 481 (rules without a host are skipped); `policy_dns/runtime.rs`, `MAX_MAPPINGS` 1024, both address families together; at v0.1.14 and v0.1.15 |
| os-6705 | https://github.com/ai-openshell/openshell/issues/6705 (open, `state:accepted`) |
| os-app | `docs/how-it-works/providers/profiles.mdx`, "GitHub App Installation Tokens"; `providers/github-app.yaml`; `crates/openshell-credential-issuer/src/refresh/github_app.rs`; `docs/how-it-works/gateways/configuration.mdx`, `enable_workspace_secrets`; all at v0.1.15 |
| os-tls | `crates/openshell-sandbox/src/child_env.rs`, `tls_env_vars`; `crates/openshell-sandbox/src/process.rs` and `boundary_exec.rs`, `openpty`; at v0.1.15 |
| os-attach | `docs/how-it-works/sandboxes/overview.mdx`, "Connect to a Sandbox"; `proto/openshell.proto`, `ExecSandboxEvent` |
| os-virtual | `crates/openshell-supervisor-network/src/proxy.rs` at v0.1.15: `virtual_connect_stream`, used for each transparent open, then `dial_upstream` |
| iron-tenancy | README of `iron-proxy`, section "Tenancy mode" |
| iron, again | README of 2026-12-30, section "Tunnel listener"; last release v0.67.0 (2026-12-30) |

## Our side

The repository at `e11ef753`: `spec/`, `src/broker`, `src/services/*/spec`, `src/interfaces/*/spec`, `plugins/*`, `drivers/web/proxy.py`, `drivers/web/front.py`. The follow-up read it at `240b21d4`.

<a id="levels"></a>
## Follow-up of 2027-01-01

Accessed 2027-01-01. OpenShell at v0.1.15 (`8805a42d91ce1eb1f11c4a5ec88f86d38c96e0bf`), still its latest release (2026-12-30), Apache-2.0, last push 2027-01-01, 825 open issues and pull requests; so `docs/…` and `crates/…` below mean `https://github.com/ai-openshell/openshell/blob/v0.1.15/…`. Its Docker driver in
https://github.com/ai-openshell/desktop at v0.1.15 (`c56a2d2e4de62136d64264a2d6cf8e2041525326`), Apache-2.0, 128 open. #6705 (no published driver) and #4910 (crashed gateway) are open.

| Name | Source |
|---|---|
| os-docker-src15 | `crates/openshell-driver-docker/src/lib.rs` of os-desktop at v0.1.15: `DockerSandboxDriverConfig` (only `cdi_devices` and `mounts`, a volume with `subpath`), `build_container_create_body_for_image` (`network_mode: none`, `dns: 127.0.0.53`, `cap_drop: ALL`, no runtime) |
| os-gpu | `crates/openshell-core/src/gpu.rs`, `validate_cdi_device_names` and `validate_specific_gpu_device_request` |
| os-groups | `crates/openshell-sandbox/src/boundary_server.rs`, `allows_runtime_supplementary_groups`, from line 615 |
| osd-210 | https://github.com/ai-openshell/desktop/issues/210 (open; about Podman, with the Docker driver's results) |
| os-seccomp | `crates/openshell-sandbox/src/sandbox/linux/seccomp.rs`, `build_filter_rules`; `crates/openshell-sandbox/src/linux/child_seccomp.rs`, `build` |
| os-landlock | `crates/openshell-sandbox/src/sandbox/linux/landlock.rs`, line 151 (`ABI::V3`); `docs/security/best-practices.mdx` |
| os-admission | `docs/how-it-works/gateways/configuration.mdx`, "External Resource Admission" |
| os-broker | `crates/openshell-sandbox/src/network_broker.rs`: `create_socket` (TCP and UDP alone), `connect_socket` (line 1113, unix sockets left to the kernel), `bind_socket` (line 1562, loopback alone), `classify_send` (line 1738, UDP to the name relay alone); test `unix_connect_remains_kernel_driven` |
| os-open | `crates/openshell-supervisor-network/src/proxy.rs`, `preauthorize_transparent_open`: `RelayReady` at line 966, before `dial_transparent_upstream` at line 1573 |
| os-service | `docs/how-it-works/sandboxes/overview.mdx`, "Expose Long Running Services"; `docs/how-it-works/gateways/overview.mdx`, "Configure Service Forwarding"; `docs/how-it-works/gateways/authentication.mdx`, "Sandbox service requests" |
| os-forward | `proto/openshell.proto`, `ForwardTcp` (scope `sandbox:write`) and `TcpRelayTarget` (loopback alone); `crates/openshell-supervisor-process/src/supervisor_session.rs`, line 1535 |
| os-1049, os-6529 | https://github.com/ai-openshell/openshell/issues/1049, https://github.com/ai-openshell/openshell/issues/6529 |
| os-manage | `docs/how-it-works/policies/manage-policies.mdx`, "How Changes Take Effect" |
| os-files | `crates/openshell-sandbox/src/provider_files.rs`; `crates/openshell-providers/src/profiles.rs`, line 714 ("Non-secret files") |
| os-providers-doc | `docs/how-it-works/providers/profiles.mdx`, credential placement; `docs/how-it-works/providers/overview.mdx` |
| cdi-spec | https://github.com/cncf-tags/container-device-interface/blob/main/SPEC.md (`additionalGids` since 0.7.0) |
| docker-cdi | https://docs.docker.com/engine/release-notes/28/ (28.2.0, moby/moby#49963), https://docs.docker.com/reference/cli/dockerd/#configure-cdi-devices ("since Docker Engine 28.3.0"), https://docs.docker.com/engine/release-notes/29/ (29.5.0, moby/moby#52579) |
| qemu-seccomp | https://gitlab.com/qemu-project/qemu/-/blob/v10.0.0/system/qemu-seccomp.c, `seccomp_start` |
| qemu-net | https://www.qemu.org/docs/master/system/qemu-manpage.html, `-netdev user`; `qemu-options.hx` at v10.0.0, v10.1.0 (no `hostfwd=unix`) and v10.2.0 (has it); Debian's versions: https://sources.debian.org/src/qemu/ |
| slirp | https://gitlab.com/qemu-project/libslirp at `b7ecf01b`: `src/slirp.c` (`get_dns_addr_resolv_conf`), `src/tcp_subr.c` (`tcp_fconnect`), `src/ip_icmp.c` |
| landlock | https://man7.org/linux/man-pages/man7/landlock.7.html, `LANDLOCK_ACCESS_FS_IOCTL_DEV` (version 5), `LANDLOCK_ACCESS_FS_RESOLVE_UNIX` (version 9) |
| gh-kvm | https://github.blog/changelog/2024-04-02-github-actions-hardware-accelerated-android-virtualization-now-available/ |
| gh-image | https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md |
| #606 | https://github.com/ssvenb/claude-sandbox/pull/606, branch `claude-code/20261231-3ce769`, open: `plugins/virtualization/host/vm.py`, `plugins/virtualization/spec/SECURITY.md` (SEC-150 to SEC-159 as numbered there) |
| os-path | `crates/openshell-supervisor-network/src/l7/path.rs`, head comment and `canonicalize_request_target` |
| os-spiffe | `docs/how-it-works/gateways/configuration.mdx`, `provider_spiffe_workload_api_socket_path` and "Sandbox identity through the SPIFFE Broker API" |
| os-getcred | `docs/how-it-works/providers/overview.mdx`, "Retrieve Runtime Credentials"; `docs/how-it-works/gateways/authentication.mdx`, "mTLS Operators"; `proto/openshell.proto`, `GetProviderCredentials` |
| os-profiles-15 | `providers/copilot.yaml`, `providers/claude-code.yaml` (an API key, not a subscription) |
| os-auth | `docs/how-it-works/gateways/authentication.mdx`, "Sandbox service requests" and "Browser sessions" ("Sessions expire after ten minutes or the token's expiration, whichever comes first") |
