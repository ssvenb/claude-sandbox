**Feasibility:** no assumptions

# Our parts against OpenShell

OpenShell v0.1.14 on its Docker driver, against our `spec/` at `e11ef753`. **Covered**: it does the same or more. **Partly**: some of it.
**Missing**: we would keep ours. **Conflicting**: adopting it breaks a requirement. The verdicts are **inference** from the facts named; sources in
brackets are in [sources.md](../sources.md).

**Result: 2 covered, 7 partly, 6 missing, 4 conflicting.** What it covers is the agent's container and the way out of it. What it lacks is
everything around a run; what conflicts is who holds Docker, root in the container, VPN, and restarts.

**After the user's answers (2026-12-30): 1 covered, 12 partly, 5 missing, 1 conflicting.** The one is **open internet**, which OpenShell cannot give; before that answer it was
2, 12, 5 and none, in part only with a compute driver of our own. The table
below is the first reading; what changed is in [the section after it](#after-the-relaxations).

## Part by part

| Our part | IDs | Verdict | Why |
|---|---|---|---|
| Agent's way out (today: open) | NET-04 | **Covered**, better | Deny by default, by host, program, method and path [os-rules] |
| Method and path rules of the routes | CPX-01, UPX-03 | **Covered** | `rules` and `deny_rules` with `enforce` [os-rules] |
| Credential proxy | SEC-09, SEC-23, CPX-03, CPX-09 | **Partly** | Keys stay outside, bound to host, port and path [os-providers]. Missing: our agents' logins with their refresh, credentials from a job of ours, `accessBoundary` |
| GitHub App tokens | AUTH-10, TOK-14, TOK-21 | **Partly** | Same minting [os-profiles], and the agent gets a placeholder instead of the token. We must know the installation and repository IDs, which token-auth looks up (TOK-10); its read-only token for all repositories (TOK-33) needs a second provider, whose variable must differ, and a list of at most 500 repositories |
| Google | AUTH-37..AUTH-40, VM-59 | **Partly** | Keys and logins only; not our own identity provider, no impersonation [os-minter]. Our service could mint and push each token in as an "external" credential [os-profiles] |
| Identities and handshake | SVC-25, SEC-97, SEC-103, SEC-104 | **Partly** | TLS and JWTs for its own three connections [os-arch]. Nothing for our services, their operations or callers (SVC-27) |
| Isolation of runs | NET-01..NET-05 | **Partly** | Stronger for the agent, which has no network at all [os-docker]. Nothing for a run's executor and other containers |
| Demo and VS Code | SBX-13, NET-03, SEC-131, WEB-111 | **Partly** | Each could be a sandbox of its own with a URL of its own [os-gw], sharing the files by a labelled volume [os-runtimes]. Tying them to the run's end would be ours |
| Conversations and resuming | rule 16, SBX-07, SBX-44 | **Partly** | Keeps files, runs commands, attaches a terminal [os-sandboxes]; knows no conversation, prompt or chat |
| Job executors | JOB-01..JOB-14, SEC-29, SEC-81 | **Missing** | No place for trusted code of a run [os-ext] |
| gcp-vm broker | SBX-38, SBX-39, VM-101 | **Missing** | The same. It could be a service the policy lets the agent reach |
| Orchestrated sessions | ORC-65, ORC-190, ORC-302 | **Missing** | Child sandboxes share the parent's policy, are experimental and know no role, project or branch [os-child] |
| Web UI, roles, project groups | WEB-*, SET-* | **Missing** | A terminal UI; its workspaces and roles are for teams on a gateway, not for what an agent is to do |
| Polling | POLL-10, rule 27 | **Missing** | Not its subject |
| Three agents with their sign-in | AGS-08, SBX-57 | **Missing** | Example profiles for Claude Code and Copilot take keys and tokens; no subscription login [os-providers], [os-3331] |
| Docker broker | SEC-17, SEC-105, SEC-108, SEC-111, SEC-118 | **Conflicting** | See 1 |
| Root and Docker in the sandbox | SEC-02, VIRT-02, PERM-02 | **Conflicting** | See 2 |
| VPN | VPN-05 | **Conflicting** | Needs `NET_ADMIN` and `/dev/net/tun`; it grants neither [os-security], [os-docker-src] |
| Restarts and updates | SVC-37, SVC-38, SBX-31 | **Conflicting** | See 3 |

<a id="after-the-relaxations"></a>
## After the relaxations

| Part | Was | Now | What it takes |
|---|---|---|---|
| Docker broker | conflicting | **partly** | One caller by certificate; the driver apart from the gateway. The broker stays for the stack, images and side containers ([06](06-broker.md)) |
| Root and Docker | conflicting | **partly** | No root; Docker in a sidecar that OpenShell neither starts nor guards ([07](07-docker-sidecar.md)) |
| VPN | conflicting | **partly** | For one run only with a changed driver ([08](08-vpn-upstream.md)) |
| Restarts | conflicting | **partly** | We stop, start and continue; the workspace must outlive the pause ([09](09-restarts.md)) |
| Agent's way out | covered | **conflicting**, a workaround to be tried | Agents need open internet; a policy cannot allow every public host ([10](10-users-answers.md#open-internet)). A proxy of ours beside its rules may do ([12](12-poc-openshell.md)) |
| Job executors, gcp-vm broker | missing | missing, **but no objection** | They may be shared and stay outside OpenShell ([11](11-shared-trusted.md)) |
| Three agents with their sign-in | missing | **partly** | Our credential proxy as an allowed host ([options](../options.md#what-was-called-missing)) |

## The conflicts that decide it

As first read. Conflict 1's comparison is corrected in [06](06-broker.md#the-gateway-without-dockers-socket): with the driver apart, the gateway is worth about what our sandbox service is.

1. **Who holds Docker.** Its gateway has Docker's socket, which is root on the host, **and** all stored credentials. With us, the one container that may
   ask for containers can only ask the broker for typed operations, cannot become root on the host, and does not hold the signing key
   ([what it can reach](../../../src/broker/spec/ARCHITECTURE.md#what-the-sandbox-service-can-reach)). A taken-over gateway would be worth more than any
   part of ours. A way round it, untested: OpenShell takes a compute driver of one's own over a socket [os-drivers], and that could sit on our broker.
2. **Root in the container.** Our agent may use `sudo` and have its own Docker daemon under Sysbox. OpenShell refuses both by design.
3. **Restarts.** Its gateway stops the sandboxes when it stops ([restarts](01-openshell.md#restarts)). Our agents run on through every update.

## Security requirements, seen from OpenShell

| Requirement | With OpenShell |
|---|---|
| SEC-01, SEC-08 boundary at the container, all from it hostile | Met, and hardened by Landlock and seccomp |
| SEC-09 no long-lived key inside | Met |
| SEC-10 short-lived credentials handed in as files | Not needed for HTTP: the agent sees placeholders only |
| SEC-15, SEC-16 a run's routes for itself alone | Met by a supervisor for each sandbox |
| SEC-17 the user not in the `docker` group | Broken by its usual installation, whose installer checks that the user can open Docker's socket [os-container]; avoidable if the gateway runs as another user |
| DEV-73, CPX-10 no way to the host's loopback | At risk: the supervisor is on the host's network by default, and a policy may name `host.openshell.internal`. Bridge mode avoids it [os-config] |
| SEC-105, SEC-118 typed operations, no host path | Weaker: labels approve volumes, host mounts are off by default; the holder of the socket is not limited |
| SEC-113 local users reach what the agent listens on | Better: the agent has no address |
| SEC-140 the signing key never leaves its service | No equivalent; keys of a provider lie in the gateway's store |

**Confidence:** high on the conflicts, medium on "partly" verdicts, which hide work nobody has tried.
