**Feasibility:** no assumptions

# A KVM broker for the `kvm` switch

Analysis of 2026-12-30 for [issue #588](https://github.com/ssvenb/claude-sandbox/issues/588), at `3fe72bbc`. [Plan](plan.md) · [Options](options.md) · [Sources](sources.md)

## Answer

**Yes, a broker can serve it, and best with each VM in a container of its own beside the broker**, not with QEMU inside the broker. Nothing was run on a host with KVM: ASM-83 to
ASM-91 say what a PoC has to show, the first three before anything is built.

| Question | Answer | Page |
|---|---|---|
| 1. Can a plugin's process have `/dev/kvm`? | No: the Docker broker refuses it. A container started with `register_container` can, by the code, **without a change to the Docker broker** | [01](findings/01-device-and-container.md) |
| 2. Can its user open it? | Yes, run as `<uid>:<the device's gid>`: outside Sysbox the group's number is the host's | [01](findings/01-device-and-container.md#can-its-user-open-the-device) |
| 3. How does the agent reach the VM, and what does it lose? | `ssh` through the broker, as gcp-vm. One new network between broker and VM is needed. It loses raw QEMU flags; nested KVM in the VM can give them back | [02](findings/02-reaching-the-vm.md) |
| 4. How does the limit work? | A number for this machine and one for the project; at the limit `vm up` is refused. Claims in the plugin data service; the core removes what is left over | [03](findings/03-limit.md) |
| Which image does the VM boot? | `vm up --image URL`, **fetched by the agent's own `vm` command**, with a default the project sets | [04](findings/04-image-choice.md) |
| 5. What changes? | The virtualization plugin and the sandbox service. Not the Docker broker, not the installers. It splits into four parts | [05](findings/05-changes.md) |
| 6. Alternatives? | Compared, with the questions only the user can answer | [options](options.md) |
