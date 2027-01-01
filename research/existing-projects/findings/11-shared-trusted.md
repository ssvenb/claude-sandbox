**Feasibility:** open

# One shared container for trusted code

Of 2026-12-30, after [the user's answers](10-users-answers.md) 2 and 6: trusted code may share a container, also between runs. What does that simplify, whatever becomes of OpenShell? Our side at
`ada5fc3d`. Replaces the verdict of [05](05-simpler-target.md#one-trusted-container-for-each-run) on merging, which still kept runs apart. Verdicts are **inference**.

## In short

**The trusted containers of a run can go: its executor, its own container and gcp-vm's broker become processes of shared containers.** A run then has only untrusted containers. The gain is
fewer kinds of containers, networks and handovers, not less protection against the agent. Do it **after** interrupted runs can go on, since a restart of a shared container then
interrupts every run.

```mermaid
flowchart LR
  subgraph stack["the stack, trusted, shared by all runs"]
    svc["services, credential proxy with CONNECT"]
    ex["executor: jobs of all runs, listens nowhere"]
    ses["runs: holders and the runs' processes"]
    vm["gcp-vm broker for all runs"]
  end
  subgraph run["one session, untrusted, a container each"]
    agent["agent"]
    dk["Docker sidecar"]
    demo["demo"]
    ed["editor"]
  end
  agent --> svc
  agent --> vm
  agent --- dk
  ex --> svc
  ses --> svc
```

## Container by container

| Today, for each run | Could become | How hard | Verdict |
|---|---|---|---|
| **Executor** (SBX-32, JOB-02) | the stack's executor takes the jobs of all runs | **Small to medium.** Fact: a job is already a process of its own, handed its kind, tokens and environment with its start, and killed with all it started (JOB-01, JOB-11). To change: the plan's files, today at one place in the run's container, get a directory for each job; one executor connects for many runs (JOB-10) | **Do it** |
| **Run's own container**: holder and the run's process (SBX-27, SBX-32) | a process for each session in one shared container | **Medium.** Someone must start them there: a job of that container, as with the executor | **Do it second** |
| **gcp-vm's broker** (SBX-38, SBX-39) | one broker for all runs | **Medium.** It must tell runs apart by their secret, which exists (SBX-39, SEC-115), and keep a VM for each | **Do it, in a container apart** |
| **VPN container** (new, [08](08-vpn-upstream.md)) | stays, one for each run with a VPN | Two VPNs may use the same addresses and names, so each needs a network namespace of its own | Trusted, but not shared |
| **Agent, sidecar, demo, editor** | stay | Untrusted | Never shared between sessions |

**Why gcp-vm apart.** Not for mistrust of plugins. It listens to agents, and the executor holds the keys of all runs. A mistake in its small server should not open that room. The credential
proxy stands in the same place today, with the same exposure, and is accepted. So "apart" means one more shared container, not one for each run.

## What goes with them

| Goes | Why |
|---|---|
| Networks `R-own` and `R-own-out` (NET-01), two of at most seven | only trusted containers were on them |
| Secrets handed to each run's trusted containers (SEC-116, SEC-117) | nothing to hand over |
| `start_process` as an operation that starts containers (SBX-38, SBX-39, SBX-56) | its only user is gcp-vm |
| Watching those containers beside their connections (SBX-34, JOB-12) | one container of the stack in place of two for each run |

Shared, but still true: **a process for each run's hooks**, so that one run's hang or crash is not another's (SEC-29, SEC-81), and jobs killed at the run's end.

**What is given up.** One run's plugin code could read another run's keys (SEC-117). Answer 2 accepts that. A leak of memory or disk of one run's hooks meets all. An update of that container interrupts
all runs, where today none is touched (SVC-38, rule 17).

## Does the Docker broker go too?

Answer 6 lets the sandbox service hold Docker's socket itself.

| | Broker as today | Socket in the sandbox service |
|---|---|---|
| Sandbox service taken over | no root on the host (SEC-105, SEC-118) | **root on the host** |
| Code | 3,526 lines, of which `stack.py` 1,236 | `stack.py` stays: somebody without the `docker` group starts the stack and `run.sh` gets its token there (SEC-17, SEC-125). The wire between the two goes; the building of requests and **the checks should stay**, as a library |
| Mistakes | caught by a second program | caught by the same |

**Allowed, but not advised for its own sake.** The sandbox service reads what agents print and write (SEC-08), so it is the trusted part most exposed to them. The saving is one socket and its protocol.
**With OpenShell it is another matter:** there the driver needs the socket anyway, and a sandbox service with the socket could start the sidecars and VPN containers and build images. Then the broker's container half goes,
and `stack.py` remains. This closes the gap that [06](06-broker.md#what-cannot-go) left.

A broker in a container is looked at from the side of updates in `research/compose-update/` (branch `claude-code/20261230-b10f3e`, page 04), which finds that the socket alone is root on the host.

## Order

1. Interrupted runs go on ([09](09-restarts.md)).
2. The executor, then gcp-vm's broker, then the runs' own container. Each step stands alone.
3. Not now: the socket.

## Requirements that would change

| ID | Change |
|---|---|
| Rule 17, SBX-32, JOB-01, JOB-02, JOB-10 | a run's jobs under a shared executor; the run's process in a shared container |
| SVC-38, SBX-34, JOB-12, JOB-13 | a restart of a shared container interrupts runs |
| SEC-116, SEC-117, SEC-147 | hold between trusted and untrusted, no longer between runs |
| SEC-29 | a process for each run stays; its container does not |
| SBX-38, SBX-39, VM-58, SEC-82 | one broker of gcp-vm for all runs |
| NET-01, NET-04, NET-07 | the run's own network goes |
| SEC-111, STK-14 | only if the socket moves |

**ASM-78** tests the shared executor. ASM-53, a merged container for **each** run, decides nothing any more.

**Confidence:** high that it can be done, medium on the effort: the code was read for the executor's interface, not for each of its assumptions.
