**Feasibility:** open

# OpenShell's MicroVM driver

The user's question: "They also run in openshell, would that be a better option for us?" Of 2027-01-01. OpenShell at **v0.1.15** (`8805a42d`, still the latest), its driver in the `desktop` repository at `84ad7a01`. Read, not run. Names in brackets are rows of [sources.md](../sources.md).

## Verdict

**No, not as it is.** In its VM the agent is not root and cannot run Docker, which we need. So it brings a microVM without the one thing that a microVM is good for here. For the rest it is OpenShell as the wiki knows it, in its least finished form.

**That changes with a release in which Docker runs in the guest**, not already when issue [#5925](https://github.com/ai-openshell/openshell/issues/5925) is closed. The issue asks for root and Docker, and is accepted. The open pull request that would close it brings root, but [Docker failed in it](#pr-5932).

## What it is

| | |
|---|---|
| **Rests on** | libkrun; QEMU only for graphics cards ([osvm-readme]) |
| **State** | **"Experimental. The VM compute driver is under active development"** ([osvm-readme]). Never chosen by itself ([osvm-runtimes]) |
| **Getting it** | The project's Linux builds have the Docker and Podman drivers only. For the VM: **build it ourselves**, and bring a guest kernel ([osvm-readme]) |
| **Host** | `/dev/kvm`; x86-64 or ARM; `e2fsprogs`. The supervisor runs on the host itself |
| **Agent in the VM** | **Not root, no capability, `no-new-privileges`**, mounts and new namespaces blocked ([os-5925], [os-6522]) |
| **Docker in the VM** | **No.** #5925 names `dockerd` among what does not work |
| **Network** | No network card. Everything goes through the supervisor on the host ([osvm-runtimes]) |
| **Our volumes** | Host directories only, **three at most on x86**, and "libkrun does not confine a compromised guest kernel to the configured source directory" ([osvm-runtimes]) |
| **Memory, CPU** | One size for all sandboxes of the gateway, 2 GiB and 2 CPUs by default |
| **Start** | 10 to 30 s the first time ([osvm-readme]) |

**Policies, credentials, `service expose`:** the same as with Docker, **by the source**: the supervisor on the host does all three, and the README says that authentication and forwarding come from the shared code. Not tried. **Inference**, high for policies and credentials, medium for `service expose`.

<a id="one-driver"></a>
## The wiki's earlier sentence, checked again

[Page 16](../../existing-projects/findings/16-sandbox-limits.md#kvm) says: "OpenShell's own MicroVM driver runs a whole sandbox in a VM. That gives the agent no machine in which it is root, and a gateway has one driver."

| Part | Still right? |
|---|---|
| No machine in which the agent is root | **Yes**, in every release. Root is [in the works](#pr-5932) |
| One driver for a gateway | **Yes**: "A gateway uses one driver at a time" ([osvm-runtimes]). The older list of drivers is refused by now |

**Why it weighed so there:** that page looked for a way to give the agent a VM of its own for Docker and KVM. A VM whose user has no root is none. Today's question is another one, a VM **as** the sandbox, but it ends at the same point, since Docker is a must for us.
The second part means: demo, VS Code and agent would all be VMs, or there would be a second gateway for the ordinary ones.

<a id="pr-5932"></a>
## Root in the guest: how far it is

[#5932](https://github.com/ai-openshell/openshell/pull/5932) would add `--privileged`, together with [desktop#103](https://github.com/ai-openshell/desktop/pull/103). Both are open. **Facts** from its discussion, up to 2026-12-29 ([os-5932]):

- **Reviewed in several rounds since 2026-12-14, not approved.** The review bot's six first findings were resolved; one on the renewal of credentials was left to the maintainers on 2026-12-18. A reviewer reported a further fault in how file rules are matched on 2026-12-29.
- **Tried by its author** on ARM64: boot, restart, the workspace's file rules.
- **Tried by a user on x86-64, in a nested VM** (2026-12-28). Root, writing to the workspace and allowed egress worked. **Docker did not:** `dockerd` ran only with `--storage-driver=vfs` and without `iptables`, and **`docker run` failed before any container started**, as the guest's protection refuses a mount that `runc` needs. `apt-get install` failed for some packages.
- The same user asks whether merging it should close #5925 at all, as the issue names `dockerd` with ordinary networks as a condition. No answer yet.

So #5925 may be closed with Docker still not working.

## The open points on OpenShell, with this driver

| Open point | With the MicroVM driver |
|---|---|
| **Open internet** ([#3856](https://github.com/ai-openshell/openshell/issues/3856), open) | **The same**: same policies, same way round by a proxy of ours (ASM-79, not tried with a VM) |
| **Claude's login outside** | **The same**: the host adds it (ASM-47, ASM-75, each waiting for a real login) |
| **A restart of the gateway ends the runs** | **Worse.** Each VM is stopped and started, and the disk may be damaged for good ([#6524](https://github.com/ai-openshell/openshell/issues/6524), open; a flush before the stop is documented by now). No suspending either |
| **Weekly releases** | **Worse**: also the driver, the kernel and the guest's parts to build each time |
| The four gaps of [the options](../../existing-projects/options.md) (ASM-79, -47 or -75, -83, -84) | all still open, and shown with the Docker driver at most |
| Docker beside the agent (ASM-73, `doable`) | would still be needed: a Sysbox or other container outside the VM |

What the [PoC](../../existing-projects/findings/12-poc-openshell.md#results) showed counts for the **Docker** driver. Nothing of it was shown with this one.

**What would have to be shown first:** that Docker runs in the guest of a release, which is ASM-128. Worth trying once a release has `--privileged` and its notes or #5932 say that the failure above is mended.

**Confidence:** high on root, Docker, state and the one driver; medium on what works the same.
