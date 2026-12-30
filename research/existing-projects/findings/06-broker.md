**Feasibility:** doable

# Can OpenShell replace our Docker broker?

Follow-up of 2026-12-30, item 1. OpenShell at v0.1.14, its Docker driver at `94d6a576`, our side at `240b21d4`. Names in brackets are rows of
[sources.md](../sources.md). Builds on [conflict 1](02-mapping.md#the-conflicts-that-decide-it). We ran nothing.

## Verdict

**For the agent's containers yes, for the whole broker no.** One caller of ours can be the only one that starts sandboxes, and the gateway need not hold Docker's
socket. Three things of the broker stay, because OpenShell has no place for them: bringing up the stack, building images, and the containers
that are no sandbox (a run's executor, the gcp-vm broker, and now a Docker sidecar and a VPN container).

**Since the user's answers (2026-12-30)** a trusted container may hold the socket, and trusted code may be shared. Then even the broker's container half can go, `stack.py` aside:
[11](11-shared-trusted.md#does-the-docker-broker-go-too).

## Who may start containers

**Fact**, from the API's own annotations and the documentation:

| Question | Answer | Source |
|---|---|---|
| Who calls the gateway | a client certificate (mTLS) or an OIDC token | [os-gw] |
| Can one caller be the only one | **Yes.** Only our sandbox service would hold a certificate. Without OIDC, though, everyone with a certificate is **platform admin** | [os-gw], [os-ws] |
| Narrower than admin | With OIDC: the role `user` in one workspace may create, stop, delete and exec, but may not change providers or policy. Scopes separate reading from writing, **not** create from exec: both are `sandbox:write` | [os-proto], [os-ws] |
| A narrow set of operations | A gateway interceptor of ours can refuse or change create, start, stop, delete and provider changes. It never sees `ExecSandbox`, interactive exec or port forwarding, which are streams | [os-routes] |
| Can a sandbox start containers | **Not by default.** A sandbox's own token cannot call create, start, stop or delete. With `experimental_enable_child_sandboxes` **any process in it can**, whatever its policy says, but only children with its parent's policy. Leave it off | [os-sbx-methods], [os-child], [os-mcp] |
| Can an admin read the stored keys | No. `GetProviderCredentials` takes a certificate marked `OU=operator`, off by default | [os-gw] |

So the user's condition, that we decide which container may start others, **can be met**: one certificate, in the sandbox service's container alone.
Confidence: high.

## The gateway without Docker's socket

The earlier page took the gateway to hold the socket and the keys together. That is the default, not a necessity.

- **Fact.** The stock Docker driver also runs as a program of its own, with its own settings file and a unix socket for the gateway
  ([os-driver-main]). The gateway takes an external driver by such a socket, under a name that is not a built-in one ([os-drivers]).
- **Fact.** That socket accepts only a peer with the driver's own user ID ([os-driver-main]).
- **Fact.** The driver itself refuses root, gives no capability, fixes the supervisor's image, and by default takes no host path and only volumes with
  an approving label ([os-docker]).
- **Inference** (medium): the two can be two containers with one user ID, of which the driver's alone has Docker's socket. No code of ours is needed. **Confirmed** by the PoC (ASM-71, [lab/055](../../../lab/055-gateway-without-socket/README.md)); mounts and the proxy settings were not tried with the driver apart.

| Taken over, it is worth | Today: sandbox service | Gateway as shipped | Gateway, driver apart |
|---|---|---|---|
| Root on the host | no (SEC-105, SEC-118) | **yes**, by the socket | no, only what the driver grants |
| The user's stored keys and logins | **yes**, by the service key ([what it can reach](../../../src/broker/spec/ARCHITECTURE.md#what-the-sandbox-service-can-reach)) | yes | yes: its database and the key to it |
| The signing key for Google | no (SEC-140) | no, stays with us | no |
| Commands in every agent's container | yes | yes | yes |

**This corrects page 02**, which said that a taken-over gateway is worth more than any part of ours. With the driver apart it is worth about what our sandbox service is
worth. What is new is that there are then **two** such parts, and a container with Docker's socket, which STK-14 and rule 45 forbid today.

## What cannot go

| What the broker does | Under OpenShell | Remains |
|---|---|---|
| Start the stack, restart a service, status, token, export, import (`stack.py`, 1,236 of 3,526 lines) | The gateway is itself a container that somebody has to start | **Yes**, all of it (STK-08, SEC-17) |
| Build an agent's image | **No.** `--from` "does not build local Dockerfiles" ([os-sandboxes]) | **Yes**, or a BuildKit container of our own |
| Agent, demo, editor | Sandboxes, each with a supervisor | No |
| A run's executor, plugins' processes, gcp-vm broker | See below | Yes, unless they stop being containers of a run |
| Docker sidecar ([07](07-docker-sidecar.md)), VPN container ([08](08-vpn-upstream.md)) | Need Sysbox, or `NET_ADMIN` and a device. A driver setting gives neither ([os-docker-src]) | **Yes** |

### Could the trusted containers be sandboxes too?

| Way | Verdict |
|---|---|
| **As sandboxes with a policy of their own** | **Possible for the executor, poor for gcp-vm.** An executor needs no root and no capability (SEC-110), so it fits, and would gain a list of allowed hosts. But it must reach seven services as `tcp` endpoints, its key would pass through the gateway, and a sandbox accepts connections **only from inside itself** ([os-matrix]), so the agent cannot reach gcp-vm's port (SBX-39) |
| **As services for the whole gateway** (interceptor, middleware) | **No.** They judge API calls or HTTP requests; neither runs a job or holds a VM |
| **As one container of the stack for all runs** | **Possible, outside OpenShell.** The stack's executor (JOB-03) works that way already. Compose starts it, so nothing needs to start containers at run time. It gives up the wall between two runs' trusted code (SEC-117), and a restart ends every run's jobs, which item 4 now allows. gcp-vm would need to know runs apart by their keys |
| **By a compute driver of our own** | **Possible, but then the broker has only changed its shape.** The interface knows sandboxes alone ([os-driver-proto]); side containers would be a by-product of "create sandbox" |

"Companion services" beside a sandbox were asked for and declined as out of scope (#5380, [os-5380]).

**So the least that remains** is `stack.py`, the image build and, for projects that switch them on, the two side containers. The most is today's broker without the
agent's part.

## Requirements that would change

| ID | Change |
|---|---|
| SEC-111, rules 28, 36 and 45 | A second way to start containers; the driver's container holds Docker's socket |
| STK-14, SEC-110 | An exception for the driver's container (Docker's socket, the group that may open it) |
| SEC-105, SEC-106, SEC-118 | Hold for the side containers alone; for sandboxes the driver's settings take their place |
| SBX-03, SBX-10, SBX-13, SBX-43, RTM-* | Agent, demo and editor by the gateway's API |
| SEC-23, CPX-* | Only if keys move into the gateway too, which item 1 does not require |
| SEC-117, SVC-38, rule 17 | Only for one executor for all runs |

## Cost

A gateway client, an interceptor if create is to be narrowed, certificates in root's program, the driver as one more container, and following a release a week. What goes is
part of `sandbox_api.py` (1,462 lines). **Inference:** as a way to get rid of the broker it does not pay. It is acceptable as a part of adopting OpenShell for other reasons.

**Confidence:** high on who may call what, high on the separate driver (ASM-71).
