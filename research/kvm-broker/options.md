**Feasibility:** no assumptions

# Options and recommendation

| | Works with Docker on | An escape from QEMU reaches | What the agent keeps | Limit | Changes |
|---|---|---|---|---|---|
| **V. Broker, and each VM in a container of its own** | yes (ASM-85) | an unprivileged container with a disk and the device | images, typed options, nested KVM | yes | virtualization, sandbox service |
| P. Broker with QEMU in its own process | yes | the same, plus the plugin's token and the services' ports | the same | yes | those two, the Docker broker, the runs' image; `install-host.sh` again |
| ACL by a udev rule (decided against) | yes, untested | the agent's own container | everything, its own QEMU | none | `install-host.sh`; the entry is for the agent's ID in **every** Sysbox sandbox; only one that is given the device can use it |
| Refuse `docker` with `kvm` | no | as today | either one | none | virtualization, small |
| gcp-vm instead | yes | Google's machine | the same as V | Google's quota | none; it costs money and an account |
| QEMU without KVM | yes | the agent's own container | its own QEMU, much slower | none needed | none. QEMU gives no security guarantee for it (qemu-sec) |
| One broker service for all runs | yes | as V | as V | simplest: one process counts | a new service of the core, for one plugin (rule 1), or a new kind of plugin process that outlives runs |

## Recommendation: V

**Confidence: medium.** The code allows it, and the outside facts agree. Nothing was run.

- **Why V and not P.** P is what modelling it on gcp-vm suggests. But gcp-vm's broker runs no guest and opens no disk image: Compute Engine does (`instance_body`, `plugins/gcp-vm/host/broker.py`).
  What it handles of the VM is the SSH stream, which it copies unread (`relay`), and the output of its own logins, of which it reads a number (`agent_busy`). P would run QEMU, with the
  agent's guest and images, in the container that holds the plugin's token. In V the broker is left with what gcp-vm's does.
  V also needs no change to root's Docker broker.
- **Trade-offs.**
  - The agent loses its own QEMU command line. Nested KVM gives it back inside the VM, at some cost in speed.
  - An escape from QEMU leaves Sysbox's user namespace behind and lands in the host's, unprivileged.
  - One new kind of network in the core.
  - The guest no longer shares the sandbox's VPN and proxy routes.
- **What would change our mind.** ASM-85 fails: then no container of the sandbox's can hold the device this way, and the ACL or gcp-vm are what is left. ASM-87 fails: then P, which needs no new network.
- **Until it is built**, a run with both switches should say at its start that KVM cannot be opened. Today it says nothing (issue). That is a small change in the plugin alone.

The work under way on OpenShell (PR #573, PR #590) expects `sudo` and KVM to leave the agent's container. V goes the same way. If OpenShell replaces our runtime port,
`register_container` goes with it, so **part 1 is best decided after that PoC**; the plugin's part would mostly survive.

## Open questions for the user

| # | Question | Our proposal |
|---|---|---|
| 1 | Is a VM container outside Sysbox's user namespace acceptable? | yes, with the bounds of [01](findings/01-device-and-container.md#what-it-means-for-the-security-model) |
| 2 | How many VMs at once on this host, and how large? | 2, each 2 CPUs and 4 GiB |
| 3 | Nested KVM on by default? | off, a project's switch |
| 4 | The command's name, since `vm` is gcp-vm's? | another name than `vm` |
| 5 | Is losing raw QEMU flags acceptable? | yes, with nested KVM as the way out |
