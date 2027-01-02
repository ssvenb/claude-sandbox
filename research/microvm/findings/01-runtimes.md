**Feasibility:** open

# Which microVM runtimes fit under our Docker

Of 2027-01-01. **Facts** unless marked; read, not run. Names in brackets are rows of [sources.md](../sources.md).

## Verdict

**One fits: Kata Containers with QEMU.** It is the only one that Docker starts as a `--runtime` and that runs `docker exec`. Two things of ours do not work with it as they are: **the names on our networks, and a Docker daemon inside**. Both have known ways round.

Every microVM runtime needs `/dev/kvm`. On a rented virtual machine that means nested virtualization, which the provider has to allow.

## The candidates

| | A `--runtime` of Docker | `docker exec` | Our volumes | Last release, licence | For us |
|---|---|---|---|---|---|
| **Kata, QEMU** | **Yes** ([kata-install]) | Yes | Yes, by virtiofs | 4.5.0, 2026-12-18, Apache-2.0 | **The candidate**, with its [Rust runtime](#kata) |
| Kata, Cloud Hypervisor | Starts, but a user on ARM got no network; the maintainers' answer: "Only QEMU is tested and is known to be working with docker" ([kata-13763]) | – | Yes | as Kata | No |
| Kata, Firecracker | Needs another image store, `devmapper` ([kata-fc]) | – | No shared directories in Firecracker: none found in its design document | as Kata | No |
| **crun with libkrun** (`krun`) | Made for Podman; with Docker not found | **No**, still open ([crun-2090]), so no health checks either | Yes | crun 1.32, GPL-2.0; libkrun 2.0.0, Apache-2.0 | No |
| Firecracker, Cloud Hypervisor, libkrun, QEMU `microvm`, each by itself | No | – | we build it | v1.19.0 · v54.2 · v2.0.0 | No: image, network, files, `exec` and logs would be ours to write |
| smolvm, microsandbox | Not found in their READMEs; each has a command line and API of its own | by their own | by their own | [alternatives](../../alternatives/findings/03-foundations.md) | No: as a bare runtime they bring nothing that Kata lacks here, and need a second adapter |
| **gVisor** (no VM, no KVM) | Yes | Yes | Yes | daily, Apache-2.0 | Only where there is no KVM, and worse than Sysbox there, [below](#without-kvm) |
| **Sysbox**, today | Yes | Yes | Yes | 0.7.2, 2026-11-23, Apache-2.0 | 22 commits since October; alive |

<a id="kata"></a>
## Kata under Docker, as we use Docker

**Kata ships two runtimes. Meant here is the Rust one, `runtime-rs`**: the default since 4.0.0. The Go one is deprecated, still supported, without a date for its end ([kata-two]). Both start under Docker, and Kata's CI tries both with QEMU ([kata-ci]).

| Claim on these pages | Which runtime it is about |
|---|---|
| How to add it to Docker | Rust: [kata-install]. The how-to of its own, [kata-docker], describes the Go one and says so |
| The critical hole through virtiofs | **Rust alone** ([kata-2gv2]) |
| No network since Docker 26, and its repair | the repair named is the Go one's ([kata-9340]); that the Rust one gets a network rests on Kata's CI test |
| Docker 29.5's new namespace | both, repaired in both ([kata-13080]) |
| Names, the inner Docker's storage, the emptied file, the guest's kernel | both: they lie in the guest or in its agent. **Inference** for the names, high |
| A container that fails to start once and then never again, repaired 2026-10-28 | Rust ([kata-14103]) |
| 2 GiB and 1 CPU, memory not given back | both ([kata-conf]) |

| What we use | With Kata |
|---|---|
| **Adding it** | An entry in `daemon.json`. **Whether a reload of Docker is enough is open:** Docker's reference names `runtimes` among what a reload takes over ([docker-reload]), and Kata's how-to for the Go runtime reloads, but its page for the Rust one **restarts** Docker ([kata-install]). ASM-126 tries it. In any case no container has to be removed for it, as Sysbox's package wants |
| **Names on our networks** | **Broken.** Docker puts its own name server, `127.0.0.11`, into the container, and the guest cannot reach it. Open since 2023, and older under other numbers ([kata-6688]). The agent finds the credential proxy and the brokers by name (RTM-07, NET-02). Way round named there: a small name server of ours on the network, and a `resolv.conf` that points to it |
| **Two networks for one sandbox** | Docker creates the networks after the task since Engine 26, which broke Kata; repaired in the Go runtime on 2026-04-03 ([kata-9340]). Two at once: not found, so ASM-126 |
| **`/workspace`, volumes, file owners** | By virtiofs. Owners stay as they are: the guest's user 1000 is the host's 1000. **Inference**, medium |
| **Docker inside** | The daemon's storage cannot lie on virtiofs. A disk image, mounted in the guest, is the documented way ([kata-dind]). It also needs more capabilities than Docker gives. Our broker gives none but `NET_ADMIN` today, so a new feature there. **Inference**, high |
| **`kvm` in the sandbox** | Kata's guest kernel has no KVM in its configuration for x86 ([kata-kernel]): a kernel of our own would be needed |
| **VPN** | The kernel has `TUN`, no WireGuard ([kata-kernel]). AnyConnect and NetBird's user-space mode should work. **Inference**, medium |
| **File changes seen on the other side** | No `inotify` over virtiofs ([virtiofsd-203]). Our demo looks at times of change, not events (`plugins/dev-server/bin/demo-server`), so it is not hit. A project's own hot reload in the demo would be |
| **A file mounted inside a mounted directory** | **Kata empties the file on the host**, since 3.14.0, still open ([kata-14699]). Not found in what we mount today; a trap for plugins |
| **Restart of our services** | Ends no run, as now (SVC-38): the VM has a process of its own, and it is the services that are put back on the networks, not the agent (NET-06). **Inference**, high |
| **Restart of Docker** | Ends the runs, as now: we do not use live restore |
| **Pausing a session** | Not free. No checkpoint or restore ([kata-limits]); snapshots are a proposal ([kata-14505]) |

**What its maintainers test:** one container, started by Docker, that opens two connections to the internet ([kata-ci]). No network of one's own, no `exec`, no volume. Docker 26, 28 and 29.5 each broke it for a while ([kata-9340], [kata-13080]).

**Contradiction in Kata's own pages:** one says that Docker "can no longer" start Kata containers ([kata-dind]), three others say how to do it ([kata-install], [kata-docker], [kata-limits]). The second is right: users and its own tests do it.

## Memory and start

| | Found |
|---|---|
| Kata's VM | 2 GiB and 1 CPU by default ([kata-conf]). Our broker sets no limit, so each sandbox would have just that until we set a size. What a container's own limit adds was explained by a maintainer in 2024, before the Rust runtime was the default ([kata-10093]) |
| Memory given back | Off by default (`reclaim_guest_freed_memory`, [kata-conf]). Today a sandbox takes what it uses and gives it back |
| Start | Kata: no figure found. Firecracker alone: at most 125 ms to the guest's first process, at most 5 MiB besides the guest ([fc-spec]) |
| On disk | The release for x86 is a download of about 1 GB, all hypervisors included ([kata-rel]) |

**Inference**, medium: on one small machine memory is what hurts. Six sandboxes of 4 to 8 GiB each must fit at once.

<a id="security"></a>
## Holes found in the wall

| | Published advisories | Worst |
|---|---|---|
| Kata | 23: 5 critical, 6 high | **Root in the guest became root on the host** through virtiofs, in the Rust runtime, fixed in 3.31.0 ([kata-2gv2], 2026-05-21): the file server ran as root with its own sandbox switched off |
| Firecracker | 3: 2 high | – |
| Cloud Hypervisor | 5: 4 high | – |
| crun | 11: 5 high | – |
| smolvm, microsandbox | [113 and 17](../../alternatives/findings/03-foundations.md) | |
| libkrun, gVisor, Sysbox | none published at GitHub | which is no proof that there were none |

**A kernel of its own is the stronger wall** in kind: a hole in the host's kernel no longer suffices. **But not by itself better in every case.** Root in a Sysbox container is nobody on the host; behind Kata stands a file server with root's rights. **Inference**, medium.

<a id="without-kvm"></a>
## Where there is no KVM

- **Sysbox stays the only way that fits.** It was made for hosts without nested virtualization ([sysbox-readme]).
- **gVisor** runs without KVM, and even Docker inside it. But the inner daemon must run without `iptables`, and then publishes no ports ([gvisor-dind]); and it has the same trouble with Docker's names ([gvisor-faq]). Tests that use a database at `localhost` would fail.

**Confidence:** high on the table and on what is broken; medium on what should work, until ASM-126 and ASM-127.
