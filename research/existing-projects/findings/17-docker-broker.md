**Feasibility:** open

# The agent's Docker, without a sidecar

Of 2027-01-01. What "we replace it with the sysbox broker" can mean, and what the rule "all access through OpenShell" leaves of it ([decisions 6 and 7](15-levels.md#the-decisions)). Names in brackets are rows of [sources.md](../sources.md). Nothing was run.

## Verdict

**OpenShell offers nothing for Sysbox.** **Fact:** its Docker driver has no setting for another runtime ([os-docker-src15]). So every Sysbox container is outside its policies, whoever starts it: decisions 3 and 6 do not go together with 4 and 7.

**Recommendation: Docker in the agent's VM**, which runs in the agent's sandbox ([question 2](15-levels.md#questions)). Neither is decided. Then no container is outside a policy, and no Sysbox, no broker for it, no port and no certificate is needed. **ASM-110.** For hosts without KVM: a GCP VM, or Sysbox as an exception.

## The ways

| | A. Docker in the agent's VM | B. Sysbox container for the run, its API on a port of the host | C. Sysbox container without a network | D. The broker starts single containers, no daemon for the agent |
|---|---|---|---|---|
| The user's decision 6 | no: no Sysbox broker | yes, the daemon for the run on request | yes, the same | yes, the other reading |
| Who may reach it | nobody else: loopback in the agent's sandbox | OpenShell's rule, **and our certificates**, since others reach the host's port | whoever shares the volume: the agent alone | our check of each call |
| What its containers reach | **the agent's policy** | **anything**: a network that OpenShell does not know | the agent's policy | networks that we make |
| Against the rule | **nothing** | tokens of ours, and decision 4 | **one channel that OpenShell does not see**, within a session; no token, no network | networks and checks of ours |
| `docker run`, `exec`, `build` | the real thing | the real thing (lab/051) | the real thing | **imitated by us**; `build` needs a daemon again |
| Bind mounts of `/workspace` | the directory shared into the guest (9p), slower; all files belong to the agent | one volume (lab/051) | one volume (lab/051) | paths checked by us |
| Ports | at `localhost`, by QEMU's forwarding | a list of ports for each run | at `localhost`, by a forwarder | by networks of ours |
| Compose, Testcontainers | real daemon, untried | real daemon, untried | real daemon, untried | many more calls to imitate |
| A mistake of ours | harmless | harmless | harmless | **root on the host** |
| Costs | KVM, memory for a VM, 30 s or more to start (#606), gone with the gateway's restart | a daemon for each run | the same, and two small relays | a second Docker API to keep up |
| Verdict | **recommended** | no | **the smallest exception** | no |

**Each test container as an OpenShell sandbox** fails at once: OpenShell refuses images that start as root ([os-docker]), as most database images do. **Inference**, high.

## How A works

```mermaid
flowchart LR
  subgraph as["agent sandbox: one policy"]
    cli["docker client,<br/>tests at localhost"]
    subgraph q["QEMU"]
      d["dockerd"]
      t["test containers"]
    end
    ws[("/workspace")]
  end
  fp["forward proxy"]
  cli -- "127.0.0.1" --> d --> t
  ws -- "9p, same path" --> q
  q == "the agent's policy" ==> fp --> net(("internet"))
```

| Part | How |
|---|---|
| **The API** | `DOCKER_HOST=tcp://127.0.0.1:2375`, which QEMU passes on into the guest. Loopback in a sandbox is that sandbox's own, so no certificate is needed |
| **Ports** | QEMU forwards single ports, which can be added while it runs by its monitor. A small program in the sandbox adds each port that `dockerd` publishes, or `ssh -L` does |
| **Bind mounts** | `/workspace` in the guest at the same path. QEMU writes as the agent's user, so **`chown` in a container has no effect there**; a database should keep its data in a Docker volume, which lies in the guest |
| **Images** | Pulled by the proxy. Kept in a volume over the gateway's restart, else pulled anew |
| **When** | On the first use, as a VM's memory counts from its start. The memory must be allowed to the sandbox from its start on, VM included |

**Lost against today:** test containers without proxy settings have no internet; no UDP or ping; the first `docker` call waits for the VM.

<a id="no-network"></a>
## The exception C, where Sysbox is kept

The container has `--network none`. `dockerd` listens at a unix socket in a volume that it shares with the agent's sandbox, and its one way out is a second socket there, served by a forwarder **in the agent's sandbox**. That forwarder's connection to the forward proxy is checked by the agent's policy, so containers reach what the agent may reach.
**Fact:** OpenShell leaves unix sockets to the kernel ([os-broker]).

**Why it is an exception:** the sockets pass OpenShell by. It neither allows nor logs them. A later release may close this way ([landlock]). And Sysbox stays a part that the host must have, which the small Docker broker starts beside the trusted containers. **ASM-106.**

## Requirements that would change

For A: INST-09 and what else asks for Sysbox, VIRT-08, DEV-65 (the demo's Docker), and the changes named on [07](07-docker-sidecar.md#requirements-that-would-change). Rule 45 (no published port) would stay.

**Confidence:** high that Sysbox and the rule exclude each other; medium on A: each part is ordinary, the whole was never run.
