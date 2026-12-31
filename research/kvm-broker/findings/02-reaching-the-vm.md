**Feasibility:** open

# Reaching the VM, and what the agent loses

Code at `3fe72bbc`; [sources](../sources.md) accessed 2026-12-30.

## The path

```mermaid
flowchart LR
  agent["agent: kvm up, ssh kvm"] -- "R-agent, port and secret (SBX-39)" --> broker["broker (start_process)"]
  broker -- "new: an isolated network for these two" --> vm["VM container: QEMU"]
  vm -- "outbound network of its own (NET-04)" --> net(("internet"))
```

- **Agent to broker:** exactly gcp-vm's. The process serves a port under the plugin's name, takes a request only with the secret (SBX-39, SEC-115), and
  `ssh kvm` runs over `kvm proxy` as a relay (as `plugins/gcp-vm/bin/vm`, `host/broker.py`, `serve`). No port of the host.
- **Broker to VM container: missing today.** A registered container is on an outbound network of its own, on one with the web UI (`served`) or with the credential
  proxy, and on no other (NET-03, `daemon.py:1587-1604`). Two containers without a common network cannot connect (RTM-07). A unix socket in a shared volume
  would break rule 45, and `workload.exec` carries no stream.
- **The smallest change:** a third way in `register_container`'s spec beside `outbound` and `served`, say `reached`: an isolated network whose
  only members are that container and the calling plugin's process. It names no plugin and any plugin may use it (rules 1 and 3).
  ASM-87 is confirmed, on an emulated host and with KVM on a real CPU (nested): SSH held for 601 s each time, and neither the agent's stand-in, another run nor the host could connect ([058](../../../lab/058-reached-network/README.md)). If the container is
  connected after its start, its program must wait for the network, and it must find its address by the network's whole `/28` block.
- **SSH keys:** the broker makes the agent's key for each VM (`put_credential`, as VM-73) and also the VM's **host key**, handed in by cloud-init's `ssh_keys`
  (cloud-init-ssh). So `ssh` can check it strictly from the first connection; gcp-vm has to learn it afterwards.

**Trap.** On its outbound network every local user of the host can reach the VM container's ports (SEC-113). QEMU's forward must therefore listen at the
address on the `reached` network alone, and QEMU's control socket must be no TCP port. 058 saw this: the host reaches the outbound address, and only the choice of the listening address keeps the port shut.

**The VM's container is on two networks** and must forward nothing between them: [05](05-changes.md#the-vms-container-is-on-two-networks).

## What the agent loses, and what comes back

| Today, where `/dev/kvm` opens | With the broker | Given back by |
|---|---|---|
| Its own image | asks for one | [`kvm up --image URL`](04-image-choice.md) |
| Any QEMU flag | typed fields: CPUs, memory, disk, UEFI, an ISO | not raw flags: `guestfwd=…-cmd:` and tap scripts run programs (qemu-opts), and a second QEMU would slip past the limit |
| `/dev/kvm` in the sandbox | none | nothing: no nested KVM (below). QEMU without KVM still runs, much slower |
| QEMU in containers of its own Docker (which #588 breaks) | none | Docker inside the VM, but without KVM |
| `hostfwd` to its own `localhost` | — | `ssh -L`; `kvm connect <port>` for a guest without SSH |
| Files at hand | copy | `scp`, `rsync -e ssh`, as with gcp-vm; no shared folder |
| Serial console, screen | — | `kvm console` over the same relay; VNC could follow |
| The guest uses the sandbox's VPN and its credential-proxy routes, being behind its network | not reached | `ssh -R` for a single port |
| As many VMs as it likes | the limit | the setting |

**Nested KVM: none at all** (the user's decision, 2026-12-30). ASM-92 is not pursued; the lab saw no nested boot ([064](../../../lab/064-nested-kvm/README.md)). With `-cpu host` alone the guest does get a
`/dev/kvm` (064), so the VM's program must take the feature away. QEMU's documentation shows the form `-cpu host,vmx=off` (qemu-cpu).
**Fact, measured on Intel** ([074](../../../lab/074-no-nested-kvm/README.md)): the guest then has no `vmx` flag and no `/dev/kvm`, its root cannot load `kvm_intel`, and a device node made by hand answers `No such device`; with `-cpu host` alone all of that works.
**Not tried:** `svm=off` on AMD. The VM's program picks the flag by the host's CPU, and the broker's tests should check it on each. The broker offers no setting for it. This also
spares the guest's way to faults of nested virtualization alone, such as CVE-2026-99312. The raw QEMU flags so have no way back with KVM's speed.

Background: the kernel's `nested` parameter has been on by default since 4.20 (nested, nested-src). It is `Y` on this machine, which is itself an OpenStack VM
(read here: `/sys/module/kvm_intel/parameters/nested`, DMI product "OpenStack Nova"). So the agent's VM is already a nested one on this host, and a VM in it would be a third
level.

**The guest's network.** QEMU's user networking opens the guest's connections from the VM's container. The guest so reaches what that container reaches: the internet and,
as the agent does today, the host's local network. With P it would also reach the services' ports. `restrict=on` cuts the guest off entirely (qemu-opts) and could be a setting.

## Assumptions

ASM-87 (the network between broker and VM): doable, not run on a bare host. ASM-92 (nested KVM is usable): inconclusive, and no longer needed. It alone keeps this page's flag `open`.
