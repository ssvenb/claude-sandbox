**Feasibility:** no assumptions

# A KVM broker for the `kvm` switch

Analysis of 2026-12-30 for [issue #588](https://github.com/ssvenb/claude-sandbox/issues/588), at `3fe72bbc`. [Plan](plan.md) · [Options](options.md) · [Lab verdicts](lab-verdicts.md) · [Sources](sources.md)

## Answer

**Yes, a broker can serve it, and best with each VM in a container of its own beside the broker**, not with QEMU inside the broker. The PoC of 2026-12-30 refuted nothing
that this rests on ([verdicts](lab-verdicts.md)). But its KVM host was an emulated one, whose kernel went down five times while VMs ran, cause unknown. **A [rerun with hardware KVM](lab-verdicts.md#the-rerun) is under way; the design should not be relied on before its verdicts.**

| Question | Answer | Page |
|---|---|---|
| 1. Can a plugin's process have `/dev/kvm`? | No: the Docker broker refuses it. A container started with `register_container` can, **without a change to the Docker broker** | [01](findings/01-device-and-container.md) |
| 2. Can its user open it? | Yes, run as `<uid>:<the device's gid>`: 20 of 20 on the emulated host. Reliable boots are still to show | [01](findings/01-device-and-container.md#can-its-user-open-the-device) |
| 3. How does the agent reach the VM, and what does it lose? | `ssh` through the broker, as gcp-vm. One new network between broker and VM is needed. It loses raw QEMU flags, and there is no nested KVM | [02](findings/02-reaching-the-vm.md) |
| 4. How does the limit work? | 2 VMs on the host, each 2 CPUs and 4 GiB, set for this machine, and a number for the project; at the limit `kvm up` is refused. Claims in the plugin data service; the core removes what is left over. QEMU's memory bound needs `MALLOC_ARENA_MAX=1` | [03](findings/03-limit.md) |
| Which image does the VM boot? | `kvm up --image URL\|FILE`, **fetched by the agent's own `kvm` command**, with a default the project sets | [04](findings/04-image-choice.md) |
| 5. What changes? | The virtualization plugin and the sandbox service, and probably the Docker broker, so that the VM's container [forwards nothing](findings/05-changes.md#the-vms-container-is-on-two-networks) between its two networks. It splits into four parts | [05](findings/05-changes.md) |
| 6. Alternatives? | Compared, with the user's decisions and what is still open | [options](options.md) |
