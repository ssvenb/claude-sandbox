# Architecture of `plugins/virtualization`

How `plugins/virtualization` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## The KVM broker

```mermaid
flowchart LR
  agent["agent's container: kvm, ssh kvm"] -- "R-agent, with the secret of SBX-39" --> broker["KVM broker: the plugin's token, no device"]
  broker -- "their isolated network, with the broker's secret" --> vm["VM's container: QEMU, /dev/kvm, no token"]
  broker -- "R-own" --> services["services"]
  vm -. "outbound network of its own" .-> net(("internet"))
```

| Part | Where |
|---|---|
| The `kvm` command | on the agent's PATH. It fetches an image itself, so the request has the agent's proxies, certificates, VPN and logins and reaches no more than the agent does. `ssh kvm` has it as its `ProxyCommand` |
| The KVM broker | one process for a run, not one for each VM, which would use up the 13 addresses of the run's own network (lab/073), started with `run.start_process` (SBX-38), which serves the agent (SBX-39). It registers the VM's container, makes the keys and the seed, relays SSH and copies an image's bytes unread |
| The VM's container | started by the broker with `register_container`: `features: ["kvm"]`, `unprivileged`, `cleanup`, `outbound`, `reached` the broker's process, `user` the user's uid with the ID of the device's group that `runtime.info` answers (lab/056), under one name for the run, so that the next VM has the same networks. A small program of the plugin's in it receives and checks the image, starts QEMU and ends with it |
| Its image | `claude-sandbox-kvm`, built from a recipe through the runtime port: QEMU, that program and the project's image, fetched with its checksum, as a layer that no container can change; of the plugin's own Debian 13 image the kernel and the initrd beside it. Old ones the sandbox service removes (SBX-63) |

**Why the VM is not in the broker's process.** The guest and its image are the agent's. What breaks out of QEMU would have the plugin's token and every service's port there, and in the VM's container has neither. It does leave Sysbox's user namespace behind and lands in the host's, unprivileged: the user accepts that.

**Booting.** Debian's boot loader resets a machine without a graphics device, so a VM that boots by its image's own has `-device VGA`. By it a login took 131 to 209 s in a VM with nested KVM, and with the kernel started directly 32 to 45 s (lab/059, lab/061); on a bare host neither was measured. So an image of the agent's has 300 s, and no
requirement promises that it is faster.

**A VM's place on the host** (VIRT-25, VIRT-41, lab/062). The brokers of all runs share the plugin data service alone, which has no conditional put:

1. The broker puts an entry of its run, by which `data.runs()` tells of it, and then a claim as the plugin's own entry, `vms/<RUN_ID>`.
2. It lists the claims, removes those of runs that are not open, and counts the others.
3. Over `hostVms` it withdraws its claim and, after a pause of random length, tries twice more before it refuses: of two that ask at once both may have withdrawn. It never ranks the claims by name: that let 5 VMs run at a limit of 2.

A run counts as closed some seconds after its connections went (SVC-34), a little before or after its container goes: for these seconds one VM more can run. "The host" is the stack's: what others start beside the sandbox is not counted.

**Who ends a VM.** The broker holds one connection to the program in the VM's container for as long as the VM is to live. `kvm down` asks on it for QEMU's end; once the connection is gone and does not come back within 20 s, the program ends QEMU itself, also where the broker was killed (VIRT-38). So the plugin removes no container.
The host hook of the plugin watches the broker's process with `workload.inspect` and removes the claim of one that has ended. The session's end takes all of it along (SBX-14).

**An idle VM** (VIRT-42, VIRT-43) holds one of the host's few places, so the broker ends it. What counts as idle is a process of the agent's in its login's slice of the cgroup tree, which holds what `sudo` started there too, but not what the agent has a service manager or a container engine in the VM run: such a VM needs a detached process or an open
connection to stay. The broker logs in as a user of its own, so that its login does not count itself. `idleMinutes` is a setting of this machine's, beside the limit that it serves. No experiment confirms any of this.

**What the program checks of an image** (SEC-153, SEC-154), in this order, before QEMU starts: the free space and the size while it receives; the SHA-256; the header, in a few lines of its own (the backing file's offset, the bit of an external data file, the count of snapshots); then `qemu-img info` under limits of CPU time and memory, for the virtual size and once more for a backing
or data file, which caught one that the header's check let through (lab/060). QEMU is told the format and that there is no backing file, never left to guess, and no file may outgrow its limit. Afterwards the disk is enlarged to `diskGb`.
