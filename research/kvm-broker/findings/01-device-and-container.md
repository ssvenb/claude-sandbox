**Feasibility:** doable

# Which container can have `/dev/kvm`, and can its user open it?

Code at `3fe72bbc`; [sources](../sources.md) accessed 2026-12-30.

## Today

| Way to start a container | `/dev/kvm` today | What else it has |
|---|---|---|
| `run.start_process`, as gcp-vm's broker | **No.** The Docker broker refuses every feature for the kinds `run`, `executor` and `plugin` (`own_kind`, `src/broker/sandbox_api.py:199-211`), and `start_process` has no field to ask (SBX-38; `contained.py:89-106`) | the plugin's token, every service on the run's own network, the agent's network, a way out |
| `register_container`, as VS Code and a demo | **Yes, by the code.** The port takes `features: ["kvm"]` (`runtime.py`, `WORKLOAD`); the sandbox service checks name, labels, networks and mounts, not features (`daemon.py:1529-1544`); the Docker broker refuses features for its own three kinds alone | nothing but what its spec names: no token, no service |

**Fact, confidence high** for both, from the code. No plugin uses the second with `kvm` today. The lab has tried it: the unchanged broker and sandbox service took the container (ASM-85, [056](../../../lab/056-device-by-group/README.md)).

So **no change to the Docker broker or the runtime port is needed for the device**, if QEMU runs in a registered container and not in the broker's own process.

## Two shapes of the broker

```mermaid
flowchart LR
  subgraph P["P: one container, as gcp-vm"]
    a1["agent"] -- "kvm, ssh" --> b1["broker + QEMU: /dev/kvm, plugin's token, services"]
  end
  subgraph V["V: broker and VM apart"]
    a2["agent"] -- "kvm, ssh" --> b2["broker: plugin's token, no device"]
    b2 -- "SSH, control" --> v2["VM container: QEMU, /dev/kvm, no token, no service"]
  end
```

| | P: QEMU in the plugin's process | V: QEMU in a registered container |
|---|---|---|
| Docker broker | `own_kind` lets the kind `plugin` have `kvm`; root's copy is installed anew with `sudo ./install-host.sh` | unchanged for the device; [forwarding](05-changes.md#the-vms-container-is-on-two-networks) probably needs a change |
| Runtime port | unchanged | unchanged |
| Sandbox service | `start_process` takes a feature and a volume; the user's group becomes the device's | `register_container` can put the container on a network with the plugin's process ([02](02-reaching-the-vm.md)) |
| Image | QEMU goes into `claude-sandbox-runs`, by `hostPackages`, for every installation (STK-38) | an image of the plugin's own, `claude-sandbox-kvm`, built from a recipe as VS Code's is (`plugins/vs-code/host/vscode.py:271`), only where `kvm` is used |
| Disks | the root is read-only and `/tmp` is a tmpfs, so disks would lie in memory (`CONFINED`, `sandbox_api.py`) | `plugin_volume`, on disk (SBX-37) |
| Who escapes from QEMU finds | the plugin's token, every service's port, all VMs of the run | one container with a disk and `/dev/kvm` |
| A VM's end | a child process: the broker must reap it | the container's end; the session's end removes it (SBX-14, SBX-15) |

**V is better on most rows.** Its price is a new kind of network between two containers, and probably a change to the Docker broker because of it. QEMU's own documentation counts the guest and disk
images as untrusted (qemu-sec), so the process that parses them should not hold the plugin's token. That is our inference, confidence high.

**Can the broker start it?** `register_container` takes any caller `plugin:<name>@<run>` (`RUNNERS`, `daemon.py:124`), and the process that
`start_process` starts has that token (SBX-38). `src/services/sandbox/spec/ARCHITECTURE.md` names only "a hook or a page command or server" as
callers, so its text would grow by the process. ASM-86 is confirmed: answered in 5 of 5 rounds, the container gone within 5 s of the session's end on an emulated host, and within 1 s with KVM on a real CPU ([057](../../../lab/057-broker-starts-vm/README.md)).

## Can its user open the device?

**Yes, by the group, without an ACL.** With KVM on a real Intel CPU, **50 of 50 starts opened the device and booted a guest**, in five runs of ten; without the group, and under Sysbox, it was denied each time (ASM-85, confirmed;
[056](../../../lab/056-device-by-group/README.md)). That was in a VM with nested KVM, not on a bare host. Who may open the device does not depend on that; that boots are reliable does a little, since the kernel was the lab's and not the user's. On the emulated host before,
19 of 20 booted, one hung, and the kernel [went down five times](../lab-verdicts.md#the-crashes). A hang as rare as one in 50 could have been missed. The facts behind the way:

- **Fact.** Docker reads the device's mode, owner and group from the host (containerd-dev), and runc makes a **node of its own** in the
  container with `mknod`; only in a user namespace does it bind the host's node instead (runc-dev). So the container sees `0660 root:kvm` with the
  host's number.
- **Fact.** The host's group ID is known: `runtime.info` answers it (RTM-05), and the plugin reads it already.
- **Fact.** A workload's `user` may be `uid:gid`, both numbers, in the port and in the Docker broker. So the container runs as
  `<the user's uid>:<the device's gid>`. No `GroupAdd` is needed, no name for the group, no capability.
- **Fact.** Docker's default seccomp profile allows `ioctl` (seccomp).
- **Inference.** The host's udev resets, which defeat a one-off `setfacl` (issue), do not touch the container's own node: its mode and group
  are set when the container is made.
- **Support for the group's way.** QEMU's documentation says that it is possible "to launch QEMU as a non-root user and configure UNIX groups for access to `/dev/kvm`" (qemu-sec).
- **No precedent for the whole.** KubeVirt runs QEMU in pods that get `/dev/kvm` from a device plugin and are not `privileged`, but the pod its article shows runs as root with `NET_ADMIN`
  (kubevirt). It shows that the device alone is enough in a container, not that a user without root and capabilities can open it. The lab showed that (above).

**Why it fails in the agent's container.** Sysbox documents it as a limitation: host devices show up as `nobody:nogroup`, and access is denied unless
"others" may (sysbox-limits). A registered container without `nested_containers` is not under Sysbox.

**Where it does not hold:** a host whose Docker daemon has `userns-remap` on, since `create_body` sets no user namespace mode, and a host whose
`/dev/kvm` its group cannot open. The plugin can test this at the start with a container that opens the device, and stop the run with a message.

## What it means for the security model

- **The agent loses direct access to `/dev/kvm`.** To reach the host kernel's KVM by its own calls it must first break out of QEMU. The guest's kernel
  is still the agent's, so bugs that a guest can trigger stay reachable. Two of 2026 concern shadow or nested paging (CVE-2026-53359,
  CVE-2026-99312). The emulated host's crashes did not come back on a real CPU, which points to the emulated one; a fault of this kind is not ruled out.
- **What an escape reaches changes.** Today it is the agent's own container, under Sysbox a user namespace. With V it is a container in the
  **host's** user namespace, as the user's uid, with no capability and no way to gain one (`unprivileged`). That uid can touch nothing of the host
  that is not mounted, but the outer wall is thinner than Sysbox's. This is the main price. **The user accepts it** (decision, 2026-12-30).
- **`spec/SECURITY.md` needs no weaker rule with V.** SEC-110 is about the sandbox's own kinds. P would have to say there that a plugin's process may have
  a device. A new requirement should fix V's shape: the VM's container has no token, no service on its networks, `unprivileged`, and a mount of its volume alone, and [nothing forwarded between its two networks](05-changes.md#the-vms-container-is-on-two-networks).
- **Any plugin can ask for `kvm`** through `register_container` today. Plugins are trusted code (SEC-28), so this is no new hole.

## Assumptions

ASM-85 (the device opens and QEMU runs): doable. ASM-86 (the broker starts and ends the VM's container, and nothing is left): doable. Both with nested KVM on a real CPU; neither on a bare host.
