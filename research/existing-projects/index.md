**Feasibility:** no assumptions

# Could an existing project replace what we wrote ourselves?

Analysis of 2026-12-29, with a follow-up of 2026-12-30. [Plan](plan.md) · [OpenShell](findings/01-openshell.md) · [Our parts against it](findings/02-mapping.md) ·
[The others](findings/03-others.md) · [What adopting would mean](findings/04-adopting.md) · [The simpler target](findings/05-simpler-target.md) ·
[Options](options.md) · [Sources](sources.md)

The four conflicts, resolved: [the broker](findings/06-broker.md) · [Docker beside the agent](findings/07-docker-sidecar.md) ·
[VPN at the proxy](findings/08-vpn-upstream.md) · [restarts](findings/09-restarts.md)

## Answer

**No. Keep our architecture and give the agent a guarded way out. New: move Docker and the VPN out of its container too.**

- **With the user's four relaxations nothing conflicts with OpenShell any more**, but it still does not pay. It replaces little of our code, and most of what resolves the
  conflicts we would have to write ourselves.
- **1. The broker** can hand over the agents' containers. We can still decide who starts containers, and the gateway need not hold Docker's socket. The broker stays for the
  stack, for image builds and for containers that are no sandbox.
- **2. Docker in a Sysbox container beside the agent: do it, with or without OpenShell.** The agent then needs no root. One trap: its container must have `no-new-privileges`.
- **3. The VPN on the proxy's side: do it too**, once there is an egress proxy. The VPN's cookie then never reaches the agent. OpenShell can do it only for a whole gateway, unless we change its driver.
- **4. Restarts** can be survived if we stop and start the sandboxes ourselves. Today a resumed run loses unpushed files, and nobody continues a turn that was cut off.
- **None of the other projects fits as a whole** either. They need Kubernetes, are closed source, or are tools for one terminal.
- **VS Code should have an address of its own**, whatever else is decided.

The [recommendation](options.md) has the steps and trade-offs.

## Questions only you can answer

| # | Question | What it decides |
|---|---|---|
| 1 | Do your projects need open internet for the agent (web search, reading documentation), or would a list of hosts do? | Whether enforcing is worth it, or only the log and the hidden token |
| 2 | May a run's traffic be decrypted by a program of the sandbox's? | Rules by method and path, and the hidden GitHub token, need it |
| 3 | Do any projects need `sudo` **together with** Docker, or KVM? | With the sidecar, `sudo` and Docker exclude each other. KVM has no place in OpenShell |
| 4 | Which hosts and ports inside a VPN do agents need? Is a declared list enough? | The VPN at the proxy reaches declared hosts, not whole networks |
| 5 | May an interrupted agent go on by itself, spending tokens without being asked? And how long may its files be kept? | How restarts work; useful after a reboot too |
| 6 | Only for OpenShell: may a container hold Docker's socket, and may all runs share one container for trusted code? | How much of the broker could go |

## What we could not find out

- Whether any of it works as documented: nothing was run. What a PoC would test, and [in which order](options.md#assumptions-for-a-poc), is ASM-45 to ASM-53 and ASM-65 to ASM-74.
- Whether an ordinary container can join the network of a Sysbox one (ASM-65). If not, test containers are at `docker:<port>`, not at `localhost`.
- When #4910 will be fixed; it has no date.
- Whether Docker Sandboxes' licence allows use inside another product; its text was not examined.
