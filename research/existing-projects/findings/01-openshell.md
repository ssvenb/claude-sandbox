**Feasibility:** no assumptions

# OpenShell: what it is, and the leads checked

Read at **v0.1.14** (2026-12-22, commit `7cccb5af`); its Docker driver at `94d6a576` (2026-12-28) of a second repository. Names in
brackets are rows of [sources.md](../sources.md). Everything in a table is **fact** from the source named, unless it says otherwise. We ran nothing.

## In short

OpenShell keeps an agent in a container without a network. A trusted **supervisor** in a second container decides on every connection, adds
the credentials and opens the real connection. A **gateway** manages sandboxes and keeps the secrets. That is the idea our credential proxy
follows, carried further: today our agent has open internet and holds its short-lived tokens itself.

```mermaid
flowchart LR
  user["CLI, SDK"] -- "mTLS or OIDC" --> gw["gateway: sandboxes, policy, stored credentials"]
  gw -- "Docker socket" --> docker["Docker"]
  subgraph sb["one sandbox"]
    wl["workload container: agent and openshell-sandbox, no network"]
    sup["supervisor container: policy, credentials, TLS inspection"]
  end
  wl -- "unix socket in a private volume" --> sup
  sup -- "JWT of this sandbox and run" --> gw
  sup -- "approved requests, credential added" --> net(("internet"))
```

## The leads, checked

| Lead | Verdict | Source |
|---|---|---|
| Which repository is current | One project, moved: `github.com/NVIDIA/OpenShell` redirects to `ai-openshell/openshell`. The Docker, Podman and VM drivers moved to `ai-openshell/desktop` (created 2026-10-30) | [os-repo], [os-desktop] |
| Drivers for Docker, Podman, Kubernetes, microVM | **Right.** Docker is "supported for local development and single-machine gateways" | [os-matrix] |
| On Docker the workload has no network, and a separate supervisor decides and adds credentials | **Right.** `network_mode=none`; the supervisor is by default on the **host's** network, or on a bridge if so configured | [os-arch], [os-docker] |
| JWTs per sandbox and run | **Right.** Two for each run ("generation"), one for each connection; the agent's side can only verify | [os-arch] |
| Apache 2.0, version 0.1.x | **Right.** It is also a CNCF **Sandbox** project since 2026-11-10, a tier the CNCF calls experimental | [os-repo], [cncf] |
| Google tokens from a service account key | **Right, and more:** also from a gcloud login's refresh token | [os-google] |
| GitHub App strategy in the source, perhaps undocumented | **Outdated.** `github_app_installation` is documented, with repository IDs and permissions, GitHub Enterprise Server included | [os-profiles] |
| `external_account` / federated Google credential (2026-12-30: a pull request, #5937, awaits its last review) | **Not supported.** The minter knows six strategies, none federated, and no code impersonates a service account. Its token exchange always sends a client assertion, which Google's endpoint does not take; the request to change that is open and accepted (#5897) | [os-minter], [os-5897] |
| Path rules | **Yes**: method, path and query for REST; also GraphQL, WebSocket, MCP, JSON-RPC. The default is `audit`, which only logs; `enforce` has to be set | [os-rules] |
| Exposing a service to the browser | **Yes**: a URL of its own for each service, `http://<workspace>--<sandbox>--<service>.openshell.localhost:<port>/`; without a login unless switched on | [os-gw], [os-sandboxes] |
| Long-lived sessions | **Partly**: stop and start keep the files, not the processes. See [restarts](#restarts) | [os-sandboxes] |
| Custom trusted code for each sandbox | **No** container or process of ours beside the supervisor. Middleware and interceptors are services for the whole gateway; middleware sees requests but no credentials | [os-ext], [os-mw] |
| Several containers in a sandbox | **No.** Workload and supervisor only. "Child sandboxes" are experimental, one level deep, and always have the parent's policy | [os-child] |
| A UI | A terminal UI. A web dashboard was requested and closed, with a pointer to work outside the repository | [os-2192] |

## Hard limits of its sandbox

| Limit | Source |
|---|---|
| Never root, no capability, `no_new_privs`; root is "always rejected" | [os-security] |
| `mount`, `setns`, new user namespaces, `io_uring` and others are blocked, "not a user-facing knob" | [os-security] |
| So no Docker inside: the request, which named Sysbox, was closed as stale, "not planned" | [os-4970] |
| The Docker driver's per-sandbox settings are GPUs and mounts, nothing else: no runtime, device or capability | [os-docker-src] |
| Linux 6.2 or later with Landlock; Docker Engine 28 or later | [os-matrix] |
| The gateway needs to read and write Docker's socket; not where the driver runs apart ([06](06-broker.md#the-gateway-without-dockers-socket)) | [os-container] |

<a id="found-by-the-poc"></a>
## Found by the PoC (2026-12-30)

**Facts**, from [lab/050](../../../lab/050-open-internet-proxy/README.md) at v0.1.15:

- **No binary of the Docker driver is published since v0.1.13** ([os-6705], accepted). It has to be built from the second repository's source.
- **It does not start inside a Sysbox container**: the kernel refuses a second seccomp listener (`EBUSY`). It needs a host or a virtual machine.

<a id="restarts"></a>
## Restarts

- **Fact.** The Docker driver tells the gateway to manage the lifecycle, and the gateway then **stops every running sandbox** when it shuts down
  in an orderly way, and starts them again afterwards ([os-shutdown], [os-docker-src]). This is design, not a bug.
- **Fact.** The new start has failed for users: every sandbox in `Error` after a restart, on v0.1.5 (#4910) and on v0.1.14 (#6945). Both are open.
- **Fact.** If the supervisor goes, the agent is frozen, and ended after 30 s by default unless it is recovered ([os-recovery]).
- **More precisely** (2026-12-30): #4910 is a **crashed** gateway, #6945 a restart, orderly or not, with a supervisor shared by all sandboxes; orderly restarts with one
  supervisor for each came back 12 of 12 times. See [09](09-restarts.md#what-the-two-issues-mean).
- **Inference** (high confidence): every update of the gateway ends the agents' processes. That contradicts SVC-38.

## Maturity

| | |
|---|---|
| Age, activity | created 2026-02-24; about 246 commits in the last month; a release about every week |
| Open | 604 issues, 258 pull requests |
| Promise | since 0.1.0 patch releases do not break stable interfaces, minor ones may; the latest two minor lines get fixes ([os-matrix]) |
| Practice | 0.0.x could not be upgraded in place, and every sandbox had to be made anew ([os-010]). Middleware "is still evolving" ([os-mw]) |
| Who | 14 maintainers: 11 of NVIDIA, 3 of Red Hat ([os-maint]) |
| Security | 5 advisories since November, 2 critical (both bypasses of request rules), 1 by which an agent could read a provider's secret. Fixed; they show how hard an inspecting proxy is to get right ([os-adv]) |
| NVIDIA in it | the default image comes from NVIDIA's registry and can be replaced; anonymous telemetry is on by default and can be switched off ([os-matrix], [os-repo]) |
| Claude subscription | documented for API keys only. The framework for subscription logins (#3331) was closed as not planned ([os-providers], [os-3331]) |

**Confidence:** high for what the documentation and code say; nothing here was tried.

## Contradictions between sources

- Its page on running the gateway in a container has it mount a sandbox binary from the host, by an environment variable. The Docker driver's README
  says it copies the binary in and names other settings. The first looks outdated.
- The lifecycle page says a sandbox returns to `Ready` after a gateway restart; #4910 and #6945 say it does not.
