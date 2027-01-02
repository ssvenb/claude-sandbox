**Feasibility:** no assumptions

# What a microVM would make simpler in ours, and what not

Of 2027-01-01. Our side at `60cd60b1`; the KVM broker at `origin/main`, `a75cc8d0` (#606, merged the same day, not in this branch yet). Runtime meant: Kata's Rust runtime with QEMU, the one that [fits](01-runtimes.md). Lines are counted; what would be added is **an estimate**.

## Verdict

**Little. About as many lines come as go.** Most of what one might expect to fall away is not there because of the shared kernel.

**One thing to know first: only projects with Docker on run under Sysbox.** Every other sandbox is an ordinary container with Docker's default runtime (`plugins/virtualization/plugin.py`, VIRT-02, INST-09). So Sysbox touches little of ours: one line in the broker (`src/broker/sandbox_api.py:83`), one feature, one step of the installer.

## Item by item

| Today | With Kata |
|---|---|
| **`install-host.sh` installs Sysbox**: 63 lines, and `stack.py make-way remove`. The package wants Docker restarted and no container beside it, hence INST-108, INST-151, INST-153 | **Simpler, the one clear gain.** Unpack a pinned archive and make one entry in `daemon.json`. No container is removed, and nothing is half installed: INST-151 and INST-153 go. **INST-108 goes only if a reload of Docker is enough**, which is [open](01-runtimes.md#kata) (ASM-126); if it must be restarted, no run may be open, as now. INST-12 would name Kata. Docker's restart for the build cache stays (INST-49) |
| **Docker for the agent**: a daemon inside, started by `root-init.sh` (34 lines at `origin/main`) | **Kept, and harder.** Its storage needs a disk image of its own, and the container more capabilities. Compose, Testcontainers and ports at `localhost` as now, inside the guest |
| **The name server for the inner Docker** (VIRT-10, VIRT-11) | **Kept, and a second one added**, since the guest cannot reach Docker's own |
| **Root and `sudo`** | **The same.** The agent is root in its container wherever Docker is on (SEC-02). The boundary is the container's edge already (SEC-01) |
| **`no-new-privileges`, capability rules** | **The same.** They guard **our** containers (SEC-110), which stay ordinary ones |
| **User namespaces, file owners** | **The same.** We have no code for it: Sysbox maps the IDs, Kata passes them on |
| **Security requirements that name Sysbox or the kernel** | Few: VIRT-02, VIRT-03, INST-09, RTM-05, DEV-65 and the installer's. They would name another runtime |
| **The KVM broker**, 1,305 lines without its tests (`host/broker.py`, `host/vm.py`, `bin/kvm`, `vm.Dockerfile`), there because an agent under Sysbox cannot open `/dev/kvm` | **Could go, but not with Kata as it comes:** its guest kernel has no KVM. With a kernel of ours, on a rented VM, it would be a VM in a VM in a VM |
| **`gcp-vm`** | **Kept.** Its VM is Google's, with the project's Google rights |
| **The Docker sidecar**, proposed in [option B](../../existing-projects/options.md) to get root out of the agent's container | **Not needed for the host's safety, still useful for the tokens:** root in the guest still reads what the agent holds. And a sidecar in Kata cannot share its network with the agent ([kata-limits]), so its ports would not be at `localhost` (ASM-66) |
| **Network: a network for each run, egress, credential proxy, VPN** | **The same**, but for the names |
| **Files** | Slower by virtiofs (by how much: not measured), no events from the other side |
| **Devices** | `/dev/net/tun` comes from the guest's kernel, no longer from the host |
| **Limits on CPU and memory**: none today | **Harder.** A VM must have a size, so a new setting |
| **Pausing a session** | Not free |
| **Runs across restarts of our services** (SVC-38) | The same |

## The sum

| | Product code |
|---|---|
| Goes | about 90 lines: the installer's step, `make-way remove`, its options; a few less if Docker must be restarted. Tests of it besides: a few hundred, not counted closely |
| Comes (estimate) | 100 to 150 lines: Kata's archive, its check and settings; a name server for each run; the disk for the inner Docker; the capabilities; a size for the VM |
| **Net** | **around zero**, components touched: root, broker, orchestration, sandbox service, virtualization |
| Could go later | the KVM broker, 1,305 lines, for the price of a guest kernel of ours and deep nesting |

## What stays ours whatever is below

Credentials and tokens, rights by role, orchestrator, web UI, VPN, mirrors, images: nothing of it knows the runtime. That is why the change would be small, and why it would save little. **Roles, rights and orchestration stay exactly as fine as today.**

## What would be new to keep up

- **Kata itself**: a release each month, and advisories up to "guest's root is the host's root". Sysbox comes from a `.deb`; Kata for Docker only as an archive, so **nobody updates it but our installer**.
- **Its guest kernel, guest image, agent and QEMU**, which come in that archive.
- **Docker and Kata together**: Docker 26, 28 and 29.5 each broke it ([01](01-runtimes.md#kata)). We set no upper limit on Docker's version today.
- **Two worlds** as long as a machine without KVM is to be supported: then Sysbox stays too, and everything is more, not less.

## Developing and testing it

| Where | Can it run? |
|---|---|
| **In our own sandboxes** (Sysbox) | No: they have no `/dev/kvm`. A `gcp-vm` has |
| In a microVM | Only with a guest kernel that has KVM. Docker Sandboxes does not offer it on Linux either ([sbx-497], open; by a user's report there is an experimental switch for newer Macs) |
| **On GitHub's runners** | Yes: somebody ran Kata under Docker there ([kata-14103]). GitHub calls nested VMs "not officially supported" ([gh-nested]) |

**Moving installations over** would need a script at the root, as `CLAUDE.md` says: remove Sysbox, install Kata, no run open meanwhile.

**Confidence:** high on what goes; medium on the estimate of what comes; medium that the KVM broker could go at all.
