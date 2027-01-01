**Feasibility:** open

# The user's answers, and what they change

Of 2026-12-30. Builds on [06](06-broker.md) to [09](09-restarts.md). OpenShell at v0.1.14, the points on open internet at v0.1.15 too; our side at `ada5fc3d`. Names in brackets are
rows of [sources.md](../sources.md). Verdicts are **inference** unless a source is named. Nothing was run.
Later answers, of 2027-01-01, are on [alternatives' page](../../alternatives/findings/08-users-answers.md): NetBird, AnyConnect and the other agents are not mandatory, closed source is fine.

## The answers

| # | Question | Answer |
|---|---|---|
| 1 | Open internet for the agent? | **Yes, needed** |
| 2 | May a program of ours decrypt a run's traffic? | **Yes.** Our services are trusted. Untrusted are only containers in which agents run or code written by agents may run. Credentials need not be hidden from our services or proxies |
| 3 | `sudo` with Docker, or KVM? | **No `sudo`** where Docker and apt can be provided otherwise. **Docker is a must.** KVM can be a GCP VM |
| 4 | Hosts inside a VPN | A **declared list** of hosts and ports is enough for now |
| 5 | May an interrupted agent go on by itself? | **Yes.** How long its files may be kept was not answered: **still open** |
| 6 | Docker's socket, shared trusted code? | A **trusted container may hold Docker's socket**. Trusted code may share a container; only untrusted code needs a container of its own for each session |

**On 6, a reading, not the user's words:** the user wrote "the session container may hold Docker's socket". The orchestrator that relayed it reads this as the trusted container that manages
sessions, our sandbox service, **not** the container an agent runs in. This page follows that reading.

## What falls, what stays, what is new

| Earlier objection or aim | Now |
|---|---|
| OpenShell has no place for trusted code of a run | **Falls.** It need not be of a run: one shared container of the stack, outside OpenShell ([11](11-shared-trusted.md)) |
| Its gateway holds Docker's socket | **Falls**, as an objection of principle. The driver apart (ASM-71) stays the better way, but is no condition |
| Two places with keys | **Falls.** Both are trusted |
| gcp-vm's broker cannot be a sandbox the agent reaches | **Falls**, once it is a container of the stack |
| No KVM in its sandbox | **Falls.** gcp-vm's VMs have nested virtualization (VM-50) |
| No root in its sandbox | **Falls**, if packages can be had without it ([below](#packages-without-sudo)) |
| Restarts end agents | **Weaker.** Going on is allowed; the work of [09](09-restarts.md) remains |
| A list of allowed hosts as the main gain of option B | **Falls.** See [below](#open-internet) |
| VPN to declared hosts only | **No longer a loss** |
| **Open internet through OpenShell** | **New, and a hard conflict** |

<a id="open-internet"></a>
## Open internet

### OpenShell cannot do it today

**Fact**, the same in v0.1.14 and v0.1.15:

- `*` and `*.com` are refused as hosts of a rule ([os-hosts]).
- A rule without a host opens addresses only. Its DNS skips such rules, so no name resolves ([os-dns]).
- It hands out a placeholder address for each name, never the same twice: 512 for IPv4, for the life of the sandbox ([os-dns]). A user who patched the rule ran
  out after about 500 names; then **every** new lookup failed ([os-3856]).
- The request for "any public host" (#3856) is open and not triaged. A contributor offers a change; no maintainer has answered.

**Fact:** the sandbox removes proxy variables from the agent's processes ([os-process]). **Inference** (medium): a start script of ours could set them again and send everything to a
proxy of ours, one allowed `tcp` host. Then OpenShell's own proxy, the part we would adopt it for, sees one connection to one host.

So this is the one conflict that no relaxation covers. Confidence: high.

**Since the user's later decisions (2026-12-30)** the proxy of the last paragraph is what the PoC tries, but as a hybrid: GitHub and the model hosts stay with OpenShell's rules, so it keeps its worth where it matters. See
[12](12-poc-openshell.md#open-internet-two-ways-out-of-one-sandbox), ASM-79.

### What a proxy of ours is still worth

| Gain | With open internet | Needs all traffic to go through the proxy? |
|---|---|---|
| **The GitHub token cannot be stolen** | **Full.** The agent has a placeholder, worthless elsewhere | **No**: whoever goes round the proxy has only the placeholder |
| **Rules by method and path** for GitHub | **Full**, for what is done with our token | **No**, for the same reason |
| **Hosts inside a VPN** | **Full**: reachable through the proxy alone | **No** |
| Keeping the repository from leaking | **None.** Any host can receive it | — |
| A log of where the agent went | In part: programs that use the proxy variables. Host names, not contents | For a complete one, yes |
| No way to the local network | None as proposed; a separate question | Yes, or a firewall rule |

**The point:** what is worth having needs no closed network. The agent **keeps its open way out** (NET-04). The proxy decrypts only hosts for which it holds a credential, and passes all others through
unread. That removes the largest risk of option B, programs that break under inspection, and leaves ASM-48 and ASM-49 without a decision to make.

**Plainly:** an agent that was talked into it can still send the code anywhere, and can misuse GitHub **through** the proxy while the run lasts, within the rules. The user accepts this with answer 1.

### Which proxy

| | Our credential proxy, extended | `iron-proxy` |
|---|---|---|
| Shared by all runs | **Yes, as today**: it knows the run by the key of the connection (CPX-07) and is on each agent's network (NET-02) | Its mode for many tenants wants a `Bearer` token on `CONNECT` ([iron-tenancy]), which `git` and `gh` cannot be told by a proxy address (**inference**, high). So one for each run |
| Rules by method and path, a credential from our services | has both (CPX-01, CPX-03) | has both; the token by file |
| To write | `CONNECT`, a certificate authority with certificates for the few hosts, passing through | A container and its rules for each run, the authority too |
| New dependence | none (`cryptography` is in use already) | a young program |

**Corrected on 2027-01-01:** `iron-proxy` opens TLS for every host or for none, so as the fallback (ASM-50) it would read all of a run's traffic. [agentgateway](../../alternatives/findings/04-parts.md) can open chosen hosts alone: **ASM-117**, tried the same day: [`inconclusive`](../../../lab/077-gateway-egress/README.md), as all held but a prompt answered by Claude's real API, which was not tried.

**Recommendation: extend ours.** This **reverses** the earlier order. What spoke for `iron-proxy` was egress control for each run, which is no longer wanted. **ASM-76** tests ours; if it fails,
`iron-proxy` for each run (ASM-50).

<a id="packages-without-sudo"></a>
## Packages without `sudo`

| Way | When | Verdict |
|---|---|---|
| `apt` in project-setup | known beforehand | **The default.** Exists |
| `homeInstalls`: npm, pip into the home | any time | Exists (PERM-04) |
| `docker run` with an image that has the tool | any time | Comes with the sidecar |
| **On request, by a trusted service**: the agent names packages, the sandbox service runs `apt-get install` as root in the agent's container | any time | **Worth trying.** Below |
| Rebuild the image, start anew, go on | any time | Works wherever [09](09-restarts.md) works, under OpenShell too. Slower: a build and a restart |

**On request.** The agent's processes have `no-new-privileges` and no root, so set-uid files stay harmless ([07](07-docker-sidecar.md#a-trap)). A command that the runtime starts as root is not the
agent's child. Conditions: package **names** only, checked, from the sources in the image; no options, no files. **Inference** (medium): the container may then not have every capability
dropped, as today's `unprivileged` does, since `apt` needs some; the agent as user 1000 has none all the same. The packages are lost with the container, so the request is kept with the run and repeated.
**ASM-77** tests it. Not possible under OpenShell, whose container has no capability and no root at all.

## Rule 45 and the sidecar under OpenShell

**Since the user's later decisions (2026-12-30)** rule 45 is a requirement that would change, not a blocker, so the stock driver does and the last sentence below no longer holds.

Page 07 said that the agent reaches the sidecar over a port published on the host. **That contradicts architecture rule 45** ("no published port crosses a container's boundary", the few of the stack
aside), and STK-10 for the stack itself. No answer lifts it. The same holds for our VPN relay, and for each service of ours that a sandbox is to reach. So with OpenShell either the rule gets an exception for each run, or the
supervisor is put on a network of the run's by **a changed driver**. The second is right, so **a changed driver is part of the price of A**, no longer only "for a VPN".

## Requirements that would change

| Answer | IDs |
|---|---|
| 1, 2 | SEC-10, TOK-* (the token stays outside); CPX-01, CPX-08 (real host names, `CONNECT`); **not** NET-04 |
| 3 | PERM-01..PERM-03, VIRT-05, VIRT-06, VIRT-07, VIRT-09 (`kvm`, can go; VIRT-08 is about Docker and moves to the sidecar), a new op of the sandbox service for packages |
| 4 | as in [08](08-vpn-upstream.md#requirements-that-would-change), without a closed network |
| 5 | as in [09](09-restarts.md#requirements-that-would-change) |
| 6 | [11](11-shared-trusted.md#requirements-that-would-change) |
