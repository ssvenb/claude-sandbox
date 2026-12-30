**Feasibility:** open

# Towards a PoC of OpenShell

**The PoC is done: [results](#results).** What stands before them is the plan.

Of 2026-12-30. Records what the user decided after [page 10](10-users-answers.md) and prepares the PoC of option A. Read in OpenShell's source at v0.1.15; nothing was run. Names in brackets are rows of
[sources.md](../sources.md).

## The decisions

| Subject | Decision |
|---|---|
| **Option A** | The user wants a PoC of it |
| **Aim** | In the long run, not having to maintain everything ourselves |
| **Open internet** | By a workaround, "like a proxy or similar" |
| **VPN** | None for each run. It is enough to configure which container may use it, by a proxy and access policies, say |
| **OpenShell's youth** | Accepted: "if we implement everything ourselves we have the same risk" |
| **Our requirements** | Not all of them have to stay. **Needed are:** mechanisms that isolate the agent, and code it wrote, from trusted code and our infrastructure; and settings for which agent may use what (APIs with a token, VPN, GCP roles and VMs, …). Trusted code may run shared or for each run |

So a requirement or rule in the way, rule 45 on published ports among them, is from now on **a requirement that would change, not a blocker**.

## Open internet: two ways out of one sandbox

**Inference**, the lead's idea, checked against the source; confidence medium. **ASM-79** tests it.

```mermaid
flowchart LR
  agent["agent, no network of its own"] --> sup["supervisor: policy, credentials"]
  sup -- "GitHub, model hosts: rules by path, credential added" --> up["upstream proxy of ours, holds the VPN"]
  sup -- "hosts in the VPN, only where the policy names them" --> up
  sup -- "everything else: one allowed host" --> fp["forward proxy of ours, public addresses only"]
  up --> net(("internet"))
  up --> vpn(("VPN"))
  fp --> net
```

- **How.** A start script in the image sets `HTTPS_PROXY` and `HTTP_PROXY` to our forward proxy and `NO_PROXY` to GitHub, the model hosts and the VPN's hosts. OpenShell removes such variables only
  as it starts the main process or a command ([os-process]), so what the script starts keeps them. The policy allows the proxy as one `tcp` host, reached as `host.openshell.internal`.
- **What OpenShell keeps.** Its rules and its credentials for the hosts that matter. An agent that goes to GitHub through our proxy instead has only a placeholder there.
- **What it loses.** Its rules and its log for all other hosts; our proxy can log their names.
- **Condition.** The forward proxy must refuse **private addresses, the host and our other proxy**. Else it is a way round every policy, into the VPN and our services.
- **Limits.** Programs that ignore proxy variables reach only listed hosts. No UDP. A rule names the programs it is for, so the proxy's rule must cover all; whether one pattern does is part of the test.
- The limit of about 500 names ([10](10-users-answers.md#open-internet)) does not matter then: our proxy resolves the names.

## VPN by policy

**Inference**, the lead's idea, checked against the source; confidence medium. **ASM-82** tests it. The user decided only that no VPN for each run is needed and that it is enough to configure who may use it; if
ASM-82 is refuted, another way to do that is to be looked for.

With this idea **the stock driver suffices**, with one limit: **names**.

| Point | Result |
|---|---|
| One VPN for the gateway | `https_proxy` of the driver is a container of ours that holds the VPN. All approved traffic of all sandboxes goes through it; it sends the VPN's addresses into the tunnel and the rest out ([os-config]) |
| Who may use it | The policy, deny by default: a sandbox reaches a VPN host only if its policy names it |
| HTTPS, databases, ssh | Go through it ([08](08-vpn-upstream.md)) |
| **Plain HTTP** | **Probably goes through it too, against page 08.** In a Docker sandbox each connection is turned into a `CONNECT` before it is handled, and `CONNECT` takes the upstream proxy ([os-virtual]). What is dialled directly is a request that a program sends to OpenShell's proxy as a proxy, which does not happen here |
| **Names that exist only in the VPN** | **Not by themselves.** The supervisor resolves a name as the agent asks for it, before it knows of any proxy, with the first name server of its own container ([os-dns]). `proxy_connect_by_hostname` comes too late to help. So Docker's name server must know them, or the policy names the address |
| **Who else reaches that proxy** | It must ask for a login (`proxy_auth_file`): the Docker sidecar and a demo have a network and could reach it past every policy |
| Our own services on the host | `no_proxy`, so that they are dialled directly |

So a changed driver is **not** needed for the VPN any more. Neither is it for the sidecar, whose port is published on the host with mutual TLS. **ASM-74 decides nothing any more.**

<a id="what-is-still-open-for-a"></a>
## What was open for A before the PoC

| Open | How it is settled |
|---|---|
| Open internet, Docker, restarts, sign-in, VPN | **the PoC**, below |
| Output and input of a session through the gateway's API, without loss (RTM-16), or how much loss is acceptable | after the PoC, before a decision |
| Which of our requirements change: rule 45, NET-02..NET-04, SEC-105..SEC-118, SVC-38, VPN-*, PERM-*, `kvm` | the user, after the PoC |
| Files kept over an interruption, and for how long | the user ([index](../index.md#questions-only-you-can-answer)) |
| What of ours could really go, which is the aim: the credential proxy and the GitHub minter in part, the broker's container half, networks for each run | an estimate after the PoC |

**What stays ours in any case:** the web UI, conversations, roles and orchestration, the shared trusted code, the Docker sidecar, image builds, and now two proxies. **Inference**, high.

## The PoC, in deciding order

On a real OpenShell, v0.1.15 or later, with its **stock** Docker driver in `bridge` mode, so that each sandbox has a supervisor of its own ([09](09-restarts.md#what-the-two-issues-mean)). It needs a host with Docker Engine 28 or later, Linux 6.2 or later with
Landlock ([os-matrix]), and Sysbox for the second. In full in [assumptions.md](../../assumptions.md).

| Order | ID | In short | If refuted |
|---|---|---|---|
| 1 | **ASM-79** | open internet by our proxy, GitHub and a model host by OpenShell | A is out |
| 2 | **ASM-73** | Docker's client against a daemon in a Sysbox container | A is out: Docker is a must |
| 3 | **ASM-72** | restarts, orderly and after a kill | A is out, unless a fix is near |
| 4 | **ASM-75**, or else **ASM-47** | Claude Code on a subscription | A only with API keys; the user decides |
| 5 | **ASM-82** | VPN by policy | another way to say who may use the VPN; a changed driver (ASM-74) is one |
| 6 | **ASM-71** | the gateway without Docker's socket | nothing: the gateway may have it |

**For the engineer:** the fourth needs a real Claude login, which only the user can give. The others need none of the user's: a GitHub token of the engineer's own does for the first, and stand-ins for the VPN.

<a id="results"></a>
## Results

Run on 2026-12-30 on OpenShell v0.1.15 in a virtual machine, reviewed and merged (#590). **Nothing was refuted.** Facts from the experiments' logs:

| ID | Verdict | What was seen | What it takes |
|---|---|---|---|
| ASM-79 | **inconclusive** ([050](../../../lab/050-open-internet-proxy/README.md)) | 20 of 20 public hosts by our proxy; GitHub's token added to `GET`s; model's host by placeholder; the rest refused. **Not shown:** `gh api user`, a clone of a private repository | `tls: skip` for the proxy; each command started by `exec` sets the proxy variables itself |
| ASM-73 | **doable** ([051](../../../lab/051-docker-beside-sandbox/README.md)) | attach, exec, build, port, bind mount | ports on the host for each run, terminal devices in the policy, a forwarder for `localhost` |
| ASM-72 | **doable** ([052](../../../lab/052-gateway-restarts/README.md)) | 9 of 9 back, planned and after a kill | our repair after a kill, not trusting the first phase |
| ASM-75 | **inconclusive** ([053a](../../../lab/053a-claude-through-our-proxy/README.md)) | Claude Code answers through our credential proxy, against a stand-in | a real login to show it |
| ASM-47 | **inconclusive** ([053b](../../../lab/053b-claude-by-placeholder/README.md)) | Claude Code takes OpenShell's placeholder, against a stand-in | a real `claude setup-token` to show it |
| ASM-82 | **doable** ([054](../../../lab/054-vpn-by-policy/README.md)) | HTTPS, HTTP and TCP by policy, against a stand-in network | a supervisor image of ours with a name server set |
| ASM-71 | **doable** ([055](../../../lab/055-gateway-without-socket/README.md)) | the driver apart, five calls | one more container |

**Changed by it:** the forward proxy must refuse **the host's own public address** too, which is not a private one. And our own sandboxes, which run under Sysbox, can neither run nor test OpenShell: work on it needs a virtual machine
(a gcp-vm run, or CI: **inference**, untried).

### Not covered

- **Both proxies in one gateway.** The forward proxy is the one part that could undo the VPN's policy. **ASM-83.**
- **A session's input and output.** **Fact:** a command's output comes as plain pieces without a position, and attaching to the main process replays 1 MiB at most ([os-attach]). So the API alone does not give what RTM-16
  promises. **Inference** (medium): it need not. The bridge in the sandbox writes to a file, and our service reads from a byte count on and sends input with numbers, as the bridge confirms them today (SBX-44). **ASM-84.**
