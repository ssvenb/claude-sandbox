**Feasibility:** no assumptions

# Options and recommendation

| | Works with Docker on | An escape from QEMU reaches | What the agent keeps | Limit | Changes |
|---|---|---|---|---|---|
| **V. Broker, and each VM in a container of its own** | yes (ASM-85: 50 of 50 boots, nested KVM on a real CPU) | an unprivileged container with a disk and the device | images, typed options | yes | virtualization, sandbox service, probably a line in the Docker broker ([why](findings/05-changes.md#the-vms-container-is-on-two-networks)) |
| P. Broker with QEMU in its own process | yes | the same, plus the plugin's token and the services' ports | the same | yes | those two, the Docker broker, the runs' image; `install-host.sh` again |
| ACL by a udev rule (decided against) | yes, untested | the agent's own container | everything, its own QEMU | none | `install-host.sh`; the entry is for the agent's ID in **every** Sysbox sandbox; only one that is given the device can use it |
| Refuse `docker` with `kvm` | no | as today | either one | none | virtualization, small |
| gcp-vm instead | yes | Google's machine | the same as V | Google's quota | none; it costs money and an account |
| QEMU without KVM | yes | the agent's own container | its own QEMU, much slower | none needed | none. QEMU gives no security guarantee for it (qemu-sec) |
| One broker service for all runs | yes | as V | as V | simplest: one process counts | a new service of the core, for one plugin (rule 1), or a new kind of plugin process that outlives runs |

## Recommendation: V

**Confidence: medium.** The code allows it, the outside facts agree, and the lab refuted nothing it rests on ([verdicts](lab-verdicts.md)), now also with [KVM on a real CPU](lab-verdicts.md#the-rerun).
What keeps it at medium: nothing ran on a bare host, the cause of the emulated host's crashes is not proven, a boot through GRUB, which an agent's own image needs, missed the time limits one layer deeper, and the Docker broker's change is open.

- **Why V and not P.** P is what modelling it on gcp-vm suggests. But gcp-vm's broker runs no guest and opens no disk image: Compute Engine does (`instance_body`, `plugins/gcp-vm/host/broker.py`).
  What it handles of the VM is the SSH stream, which it copies unread (`relay`), and the output of its own logins, of which it reads a number (`agent_busy`). P would run QEMU, with the
  agent's guest and images, in the container that holds the plugin's token. In V the broker is left with what gcp-vm's does.
  V needs no change to root's Docker broker for the device, but probably a small one so that the VM's container forwards nothing. This was an argument for V and no longer is; the first one carries it.
- **Trade-offs.**
  - The agent loses its own QEMU command line. Nothing gives it back with KVM's speed, since there is no nested KVM.
  - An escape from QEMU leaves Sysbox's user namespace behind and lands in the host's, unprivileged. The user accepts this.
  - One new kind of network in the core.
  - The guest no longer shares the sandbox's VPN and proxy routes.
- **What would change our mind.** A guest hangs or brings the machine down on the user's host, which did not happen in 103 VM starts on a real CPU: then no container of the sandbox's can hold the device this way, and the ACL or gcp-vm are what is left. (ASM-87, the new network, is confirmed, so P is not needed for that.)
- **Until it is built**, a run with both switches should say at its start that KVM cannot be opened. Today it says nothing (issue). That is a small change in the plugin alone.

The work under way on OpenShell (PR #573, PR #590) expects `sudo` and KVM to leave the agent's container. V goes the same way. If OpenShell replaces our runtime port,
`register_container` goes with it, so **part 1 is best decided after that PoC**; the plugin's part would mostly survive.

## Decisions of the user (2026-12-30, the fifth 2026-12-31)

| # | Question | Decision |
|---|---|---|
| 1 | Is a VM container outside Sysbox's user namespace acceptable? | yes |
| 2 | How many VMs at once on this host, and how large? | 2, each 2 CPUs and 4 GiB, configurable in the host's settings ([03](findings/03-limit.md#where-it-is-configured)) |
| 3 | Nested KVM? | none at all; ASM-92 is not pursued ([02](findings/02-reaching-the-vm.md#what-the-agent-loses-and-what-comes-back)) |
| 4 | How is the image named? | `kvm up --image URL\|FILE`, fetched by the `kvm` command in the agent's container, with a default from the project's settings ([04](findings/04-image-choice.md)) |
| 5 | The command's name, since `vm` is gcp-vm's? | `kvm` and `ssh kvm`; gcp-vm's becomes `gcp` and `ssh gcp` ([05](findings/05-changes.md#the-commands-names)) |

We had asked whether losing raw QEMU flags is acceptable, with nested KVM as the way out. Decision 3 closes that way, so the loss is final (inference; the user did not answer that question by itself).

## Open question for the user

| Question | Our proposal |
|---|---|
| May the Docker broker set `ip_forward=0` and `rp_filter=1` for the VM's container, with `install-host.sh` run again? (new, from [05](findings/05-changes.md#the-vms-container-is-on-two-networks)) | yes, for every container on more than one network |
