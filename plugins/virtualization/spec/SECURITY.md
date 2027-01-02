# Security requirements of `plugins/virtualization`

What the virtualization plugin shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## The VM's sidecar

What breaks out of the VM lands in its sidecar, and finds there nothing that the agent does not have already.

- **SEC-150** The VM's sidecar shall have `/dev/kvm` as its one device, no capability, the workspace read-only, no route, no token and no secret but the SSH keys that it makes for its own VM. (PoC: lab/056-device-by-group)
- **SEC-154** If an image of the agent's is not qcow2, names a backing file or an external data file, holds a snapshot, is larger than `diskGb`, or takes more than 30 s of CPU time or 2 GiB of memory to be looked at, then the sidecar shall refuse it before QEMU starts with it. (PoC: lab/060-hostile-images)
- **SEC-155** The sidecar shall bound QEMU's address space to the VM's memory and 2 GiB, and start QEMU with `MALLOC_ARENA_MAX=1`, without which that bound ends it. (PoC: lab/073-qemu-limit-one-arena)
- **SEC-157** The VM shall have no hardware virtualization of its own, whatever image it boots. (PoC: lab/074-no-nested-kvm)
