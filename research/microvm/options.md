**Feasibility:** no assumptions

# The four ways, and a recommendation

Of 2027-01-01. Nothing is decided. Details: [runtimes](findings/01-runtimes.md) · [what it changes](findings/02-what-it-changes.md) · [OpenShell's driver](findings/03-openshell-vm.md).

## Side by side

Sizes are **estimates**, but for what goes with Sysbox, which is counted. In the two right columns they lean on the wiki's earlier estimate for OpenShell: confidence low.

| | Sysbox as today, with [option B](../existing-projects/options.md) | **Kata under our stack** | Docker Sandboxes under our stack | OpenShell with its MicroVM driver |
|---|---|---|---|---|
| **Wall** | Shared kernel, root mapped to nobody | Kernel of its own | Kernel of its own | Kernel of its own |
| **Docker for the agent** | Yes | Yes, with extra work | **Yes, built in** | **No** |
| **Roles, rights, orchestration** | Ours | **Ours, untouched** | Ours. GitHub's rights by the App's permissions, as now | Ours; rules by path besides |
| **Gets simpler in ours** | By B's own steps, not by the runtime | Installing: no container to remove, and no Docker restart if a reload is enough (ASM-126) | No Sysbox, no start of an inner Docker; adding of keys outside | Adding of keys outside |
| **Goes** | – | about 90 lines; INST-151, -153, and -108 if a reload is enough | the same 90 and about 50; **of the credential proxy and the GitHub minter, about 1,450 lines, a part** | of the same 1,450 a part |
| **Comes** | B's steps | 100 to 150 lines | an adapter under the runtime port, not sized: networks, attached output (RTM-16), demo and VS Code | the same kind of adapter, a forward proxy, a sidecar for Docker, our own builds |
| **Components touched** | as B says | 5, each a little | broker, orchestration, sandbox service, credential proxy, virtualization, and the plugins with containers of their own | the same and more |
| **Host** | Nothing special | `/dev/kvm` | `/dev/kvm`, a daemon and a Docker sign-in on the host; Docker supports Ubuntu 24.04 or later | `/dev/kvm`, gateway and supervisors on the host |
| **Without KVM** | **Works** | No | No | No |
| **Keeping it up** | One `.deb` | Kata, its kernel, its pairing with Docker | Docker does it | Weekly releases, own builds |
| **Price** | 0 | 0, and memory for each VM | 0 locally, closed source, and memory for each VM | 0, and memory for each VM |
| **Shown so far** | In use | Nothing | Nothing (ASM-113 to -115) | Nothing with this driver |

## Recommendation

**1. Stay on Sysbox. Do not change the runtime to make things simpler, because it does not.** Kata removes about as much as it adds. What makes ours simpler are option B's shared containers and the like, and they do not depend on the runtime.
*Trade-off:* the sandboxes go on sharing the host's kernel. A hole in that kernel stays the one way out that a microVM would close.

**2. If microVMs are wanted, then for the stronger wall, and in this order:**

| Order | Way | Why there |
|---|---|---|
| First | **Docker Sandboxes** (ASM-113, ASM-114, as proposed before) | The only way that takes work off us: wall, inner Docker and keys in one. Your concern is met: roles and orchestrator stay above it |
| Second | **Kata** (ASM-126, ASM-127) | The smallest change and open source: a second value beside `sysbox-runc`, for projects with Docker alone. Little gain besides the wall |
| Not now | **OpenShell's MicroVM driver** | No Docker, no root, experimental. Look again at a release in which Docker runs in the guest; [the pull request for root](findings/03-openshell-vm.md#pr-5932) does not bring that yet |

**So, between the two ways to a microVM that you asked about: a runtime of our own choice is better for us than OpenShell's.** It keeps Docker and leaves roles, rights and orchestration exactly as they are. But neither is worth doing for simplicity.
This says nothing new on OpenShell with its **Docker** driver, which stays undecided as it was.

**3. What to do now costs a minute:** `ls /dev/kvm` on the rented machine. If it is not there, all three microVM ways are off, and with them ASM-113 to ASM-116.

## The smallest step, if it is Kata

One more feature beside `sysbox`, chosen by a setting of the machine, for the agent's container only. The stack's own containers, demo and VS Code stay as they are at first. Sysbox stays until Kata has carried a real project for some weeks.

**Order against the experiments already proposed:**

1. `ls /dev/kvm`.
2. ASM-113 and ASM-114 on Docker Sandboxes.
3. Only if they fail, or closed source is unwanted after all: **ASM-126**, then **ASM-127**. ASM-126 can run on a GitHub runner, so it does not wait for the machine.
4. ASM-116 (smolvm) falls behind Kata: it is another tool to adapt to, and has [far more holes on record](../alternatives/findings/03-foundations.md).

Option B's steps go on beside all this. **One of them depends on the runtime:** the Docker sidecar with ports at `localhost` (ASM-66) works by a shared network that Kata does not support. Whoever wants Kata later should not build that first.

## Today, and with Kata

```mermaid
flowchart TB
  subgraph now["Today: a project with Docker on"]
    b1["Docker broker"] -- "runtime: sysbox-runc" --> a1
    subgraph a1["agent's container, Sysbox"]
      ag1["agent"] --> d1["its own Docker"]
    end
    a1 -- "names by Docker" --> p1["credential proxy, brokers"]
    a1 --- w1[("/workspace")]
    a1 --> n1(("internet"))
    k1["the host's kernel, shared"] -.- a1
  end
  subgraph kata["With Kata: the smallest step"]
    b2["Docker broker"] -- "runtime: kata" --> vm
    subgraph vm["microVM with a kernel of its own, needs /dev/kvm"]
      ag2["agent"] --> d2["its own Docker,<br/>on a disk image"]
    end
    vm -- "names by a new name server" --> p2["credential proxy, brokers"]
    vm -- "virtiofs" --- w2[("/workspace")]
    vm --> n2(("internet"))
  end
```

## Assumptions

| ID | In short | Needs | If refuted |
|---|---|---|---|
| **ASM-126** | Kata under Docker with what our broker asks for: two networks, names, volume, `exec`, output, restarts; whether a reload of Docker adds it | KVM; a GitHub runner will do | Kata is out |
| **ASM-127** | Docker inside it, without `--privileged` | KVM | Kata is out: Docker is a must |
| **ASM-128** | OpenShell's VM with root runs Docker inside | KVM, and a release with root in the guest in which `docker run` is said to work | its driver stays out |

Memory and start time are measured in ASM-126. For the rented machine that is the number that counts.

**Confidence:** high that Kata makes little simpler; high that OpenShell's driver does not fit today; medium on the order; low on the line counts for the two right columns.
