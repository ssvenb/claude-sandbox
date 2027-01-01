**Feasibility:** open

# What adopting OpenShell would mean

Option A of [options.md](../options.md), under our web UI and workflow. This page is **inference** from [the mapping](02-mapping.md), unless a source is named.

```mermaid
flowchart LR
  subgraph ours["stays ours"]
    ui["web UI, orchestrator, polling"]
    svc["services: sandbox, agent, credentials, delegation, plugin data"]
    exec["each run's executor, gcp-vm broker"]
    brk["Docker broker: stack, executors"]
  end
  subgraph os["OpenShell"]
    gw["gateway, with stored keys"]
    sup["a supervisor for each sandbox"]
  end
  ui --> svc
  svc -- "glue: create, exec, policy, tokens" --> gw
  gw --> sup
  sup --- agent["agent, demo, VS Code: a sandbox each"]
  svc --> brk
  brk --> exec
```

**Updated again after the user's answers:** the changed driver (item 4) is needed for the Docker sidecar too, and open internet is not to be had ([10](10-users-answers.md)).

**Updated 2026-12-30:** the four conflicts can be resolved, at a price ([06](06-broker.md) to [09](09-restarts.md)). Item 4 of the list below is then needed for a VPN for each run, no longer to
keep Docker's socket from the gateway. Under "What we would lose", `sudo` and KVM remain; Docker and VPN move beside the sandbox.

**After the PoC:** what adopting costs is listed anew in [options.md](../options.md#what-a-costs).

## What goes, what stays

Lines are our Python, shell and JavaScript without tests at `e11ef753`, to show proportion, not effort.

| | Parts | Lines |
|---|---|---|
| **Could go** | `src/services/credproxy`, the GitHub minter of token-auth | about 1,450 |
| **Shrinks** | `src/broker` (3,526), `src/orchestration` (2,621), the sandbox service (5,625), the credentials service (933) | part of 12,700 |
| **Stays** | web driver, orchestrator, polling, delegation, plugin data, agent service, service interface, driver, plugin and agent interfaces, most plugins, the agents | about 28,500 |

The broker stays: it brings up the stack and the runs' own containers, for which OpenShell has no place.

## What would have to be written

1. **A client of the gateway** in the runtime port's place for untrusted containers: create, stop, run commands, attach, watch. Our port promises every
   byte of output exactly once from any count (RTM-16); whether the gateway's API can give that is not known.
2. **Policies from our settings**: a project's routes, an agent's hosts and each program's path, for three agents.
3. **A token pusher** for Google and the agents' logins, which its gateway cannot mint: our services mint, then update a provider with an end date.
   A long-running client keeps working only with `stable_placeholder` ([os-profiles]).
4. **A compute driver on our broker**, if SEC-17 and SEC-105 are to hold. Its interface has 14 calls ([os-driver-proto]).
5. **Images** without root at start: ours begin as root and then drop to `node`.
6. **Tying** a demo's and an editor's sandbox to its run, and sharing `/workspace` with them.

## What we would lose

- `sudo`, Docker in the sandbox, KVM and VPN, for the projects that use them.
- Agents that run on through an update.
- One place that says who may do what: there would be two identity systems, two stores of keys, two sets of networks.
- The narrow broker, unless item 4 is built.

## Risks

| Risk | Weight |
|---|---|
| **Young, changing fast**: ten months old, a release a week, breaking changes allowed with each minor version, fixes for two of these only | high: we would have to follow |
| **Restarts fail today** on the very driver we would use (#4910, #6945) | high |
| **Inspecting proxy as the one boundary**: 2 critical bypasses in December | medium: fixed fast, but updates become urgent, and each ends the sandboxes |
| **Focus on Kubernetes**: the Docker driver now lives in a second repository | medium |
| **One vendor**: 11 of 14 maintainers are NVIDIA's. The CNCF and Apache-2.0 soften it: the code can be forked and the name is not NVIDIA's to withdraw | medium to low |
| **NVIDIA-specific parts**: default image, GPU support, telemetry; none is needed | low |

## The simpler target

(Before the relaxations.) It would not fit much better. The agent's side matches: untrusted sandbox, trusted supervisor. But the shared trusted container of a run is just
what OpenShell has no place for, and all four conflicts remain.

## Assumptions

Only if somebody still wants option A. Since restarts may now end processes, ASM-45 and ASM-46 decide nothing any more. After the PoC what still decides is ASM-79, ASM-47 or ASM-75, ASM-83 and
ASM-84 ([order](../options.md#still-to-be-shown-smallest-step-first)).

| ID | In short |
|---|---|
| ASM-45 | the agent's process survives a restart of the gateway. **Expected to be refuted**, by the source |
| ASM-46 | it does if the driver does not hand the lifecycle to the gateway; that is what a driver on our broker could do |
| ASM-47 | Claude Code works there with a subscription token that it sees only as a placeholder |

Worded in full in [assumptions.md](../../assumptions.md).
