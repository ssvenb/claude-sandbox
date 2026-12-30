**Feasibility:** open

# Options and recommendation

Of 2026-12-29, revised 2026-12-30 after the user relaxed four requirements ([what that changed](#after-the-relaxations)).

| | A. Adopt OpenShell under our UI | B. Keep ours, borrow the egress control | C. Keep ours, simplify | D. Change nothing |
|---|---|---|---|---|
| Boundary | Stronger around the agent; a second part that holds keys and starts containers | **Stronger**: the agent's open way out is closed, tokens can leave its container | Same or a little weaker | Same |
| Covers what we have | **With work**: Docker and VPN beside it, restarts by our own order; no KVM or `sudo` | Yes | Yes | Yes |
| Trusted code per run | No place for it; stays ours | As today | As today, in fewer containers | As today |
| Our code that goes | about 1,450 lines, part of 12,700 more; **not** the broker | None at first; perhaps the credential proxy's data plane later | Little: one container in runs with gcp-vm | None |
| New to write | A gateway client, policies, token pusher, the restart order, a changed driver for VPN | One container for each run, its rules from the project's settings, a certificate authority | VS Code at its own address | Nothing |
| New dependence | A large, young project at the core | A small, young program at one replaceable place | None | None |

## Recommendation: B, with one step of C, and now also the sidecar and the VPN

**Keep our architecture. Give the agent a guarded way out, move Docker and the VPN out of its container, and give VS Code an address of its own.**

The relaxations remove the reason that ruled A out: **nothing conflicts any more.** They do not make A pay. It still replaces little of our code, and each of the four
resolutions is work of **ours**: OpenShell neither starts nor guards the Docker sidecar, knows no VPN for one run, and does not carry a turn over a restart. Two of the four are worth
doing anyway, and they are what A would need first. **So B is no longer the alternative to A but the way there**, if A is ever wanted.

What those projects do better, all of them, is the agent's way out. **Today it is open**: an agent that has been talked into it can send the repository and
its GitHub token, good for up to an hour, anywhere.

```mermaid
flowchart LR
  agent["agent: no root, no capability, placeholders only"] -- "its isolated network, the only one" --> eg["egress proxy of this run"]
  agent -- "docker client" --> dk["Docker sidecar, Sysbox"]
  dk -- "the only way out" --> eg
  agent -- "routes, as today" --> cp["credential proxy"]
  cred["credentials service"] -- "current token, a file" --> eg
  eg -- "allowed hosts, methods, paths" --> net(("internet"))
  eg -- "through the VPN client" --> vpn(("private network"))
```

**In steps:**

1. **Watch.** An egress proxy for each run on the agent's network, in place of its open one, that lets everything through and logs. It shows what each project needs.
2. **Docker beside the agent** ([07](findings/07-docker-sidecar.md)). Can come before step 1. Needs `no-new-privileges` for the agent's container.
3. **Enforce by project.** A list of hosts in the project's settings; "open" stays possible.
4. **The VPN behind the proxy** ([08](findings/08-vpn-upstream.md)). Needs step 1. Ends the exception for the AnyConnect cookie.
5. **Take the GitHub token out** of the agent's container: the proxy puts it in, from the file our service renews already.
6. **Beside it:** VS Code at an address of its own ([why](findings/05-simpler-target.md)).

**Which proxy.** Try `iron-proxy` first. It has what steps 1, 3 and 5 need, and it is one replaceable program. For databases over a VPN it needs a small relay beside it. If it fails the PoC,
extend our credential proxy.

## The four items

| Item | Feasible | Under OpenShell | Regardless of OpenShell |
|---|---|---|---|
| 1. Broker ([06](findings/06-broker.md)) | **In part** | One caller by certificate, and the gateway without Docker's socket. Stack, image builds and side containers stay with our broker | Nothing to do |
| 2. Docker sidecar ([07](findings/07-docker-sidecar.md)) | **Yes** | Yes, with listed ports and our own proxy for the daemon | **Do it** |
| 3. VPN at the proxy ([08](findings/08-vpn-upstream.md)) | **Yes** | As shipped for a whole gateway only; for one run with a changed driver | **Do it**, after the egress proxy |
| 4. Restarts ([09](findings/09-restarts.md)) | **Yes**, planned ones; a crash by a repair | We stop, start and continue. The workspace must be kept | Only if a reboot should lose no work |

<a id="after-the-relaxations"></a>
## What still speaks against OpenShell

1. **Two managers of containers.** Our broker stays, so there would be two, with two sets of networks and two sets of rules for one run with Docker.
2. **A driver to carry along.** A VPN for one run, and a sidecar without a detour over the host, need the supervisor on a network of the run's. That is a change to a driver
   with a release about every week.
3. **What it replaces is small**, and unchanged by the relaxations ([04](findings/04-adopting.md#what-goes-what-stays)).
4. **Youth.** Crashes still need our repair; two critical advisories in December; the driver lives in a second repository.
5. **Losses that stay:** KVM in the sandbox, `sudo`, UDP, `localhost` for test containers without a forwarder.

**What speaks for it, more than before:** it carries any declared TCP connection without the program knowing of a proxy, databases included, where option B needs a relay. It tells programs
apart, and knows GraphQL and MCP. If B's proxy keeps growing toward that, the balance tips.

<a id="what-was-called-missing"></a>
### What the earlier pages called missing

| | Now |
|---|---|
| **Trusted code for each run** | **Still missing.** An executor could be a sandbox, gcp-vm's broker could not ([06](findings/06-broker.md#could-the-trusted-containers-be-sandboxes-too)). One executor for all runs, started by Compose, would do without starting containers, at the price of the wall between runs |
| **Subscription sign-in as a placeholder** | **Solvable without OpenShell's help.** The agent has only `proxied-on-the-host` today, and talks to our credential proxy (AGT-14). That proxy could be an allowed host of the sandbox: **ASM-74**. Pushing the token into a provider is the other way: ASM-47. A login inside OpenShell was declined (#3331) |
| **Federated Google credentials** | **Solvable today** by our service minting and pushing the token, or by the credential proxy as now. OpenShell's own way (#5937, close to review) signs with SPIFFE identities, not with our key, so it would replace our identity provider rather than use it. That a renewal cut every open connection (#5796) is reported fixed since v0.1.11 |

## Trade-offs, said plainly

- **An allowlist does not stop leaks, it narrows them.** Whoever may push to GitHub or ask a model can carry data out that way. Agents that browse the web need
  an open list, and gain only the log and step 5.
- **The proxy reads the agent's HTTPS.** Programs that bring their own certificates or pin them will fail until they are excepted, and so will test containers.
- **It carries web traffic only.** `ssh vm` of gcp-vm goes to its broker and is untouched. Databases need a declared relay; whole networks and UDP are gone.
- **More containers:** one for each run, a second with Docker, a third with a VPN; and one more program whose security notices must be followed.
- **`sudo` and Docker exclude each other** from then on.

## When to look again at OpenShell

The earlier conditions on root, VPN and surviving processes fall away. Now: when **#4910 is fixed**, **and** either a driver setting gives a sandbox a network or an upstream proxy of its own or no project of ours
needs a VPN, **and** steps 1 to 4 are done, so that what is left to compare is their proxy against ours. ASM-70 to ASM-74 would then be the PoC.

**Confidence:** high that A does not pay now; high that items 2 and 3 are worth doing; medium that B works with every tool our projects use (ASM-49 decides).

<a id="assumptions-for-a-poc"></a>
## Assumptions for a PoC

In this order. The first group decides B with items 2 and 3, the second only whether A is possible.

| Order | ID | In short | On |
|---|---|---|---|
| 1 | ASM-48 | on its isolated network, even as root, the agent gets out through the proxy alone | this page |
| 2 | ASM-49 | git, gh, npm, pip and Claude Code work through it | this page |
| 3 | ASM-65 | the agent's container in the sidecar's network: Docker's client, `localhost` ports, mounts, Testcontainers | [07](findings/07-docker-sidecar.md) |
| 4 | ASM-66 | a set-uid file from a test container gives the agent no root | [07](findings/07-docker-sidecar.md#a-trap) |
| 5 | ASM-67 | the daemon and its containers get out through the proxy alone, and pulls work | [07](findings/07-docker-sidecar.md) |
| 6 | ASM-68 | HTTP, a database and ssh inside a VPN, from an agent without any capability | [08](findings/08-vpn-upstream.md) |
| 7 | ASM-50 | git and gh work with a placeholder, across a renewal of the token | this page |
| 8 | ASM-51, ASM-52 | VS Code's address: the gap, and its repair | [05](findings/05-simpler-target.md#assumptions) |
| 9 | ASM-53 | only if the trusted containers are to be merged | [05](findings/05-simpler-target.md#assumptions) |
| A1 | ASM-70 | the gateway works without Docker's socket, the stock driver apart | [06](findings/06-broker.md) |
| A2 | ASM-71 | stop, new gateway, start: every sandbox back with its files; the same after a crash | [09](findings/09-restarts.md) |
| A3 | ASM-69 | an agent cut off in a turn carries on from the note; of use without OpenShell too | [09](findings/09-restarts.md) |
| A4 | ASM-74, ASM-47 | the subscription, by our credential proxy or by a provider | this page, [04](findings/04-adopting.md#assumptions) |
| A5 | ASM-72 | Docker's client through the supervisor | [07](findings/07-docker-sidecar.md#through-openshell) |
| A6 | ASM-73 | a changed driver puts the supervisor behind a run's VPN | [08](findings/08-vpn-upstream.md) |
| — | ASM-45, ASM-46 | decide nothing since restarts may end processes | [04](findings/04-adopting.md#assumptions) |
