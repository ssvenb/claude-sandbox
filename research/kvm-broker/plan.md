**Feasibility:** no assumptions

# Plan: a KVM broker for the `kvm` switch

Written 2026-12-30 on `claude-code/20261230-e4ebaa`, after the project's documents were read and before the pages. Code is cited at
`3fe72bbc`.

**Question.** Can the virtualization plugin's `kvm` switch be served by a KVM broker, modelled on gcp-vm's, instead of passing the host's
`/dev/kvm` into the agent's container? And, added by the user the same day: how does the agent say which image the VM boots, best by a URL?

**Decision it serves.** How [issue #588](https://github.com/ssvenb/claude-sandbox/issues/588) is resolved. With `docker` and `kvm` both on,
the agent cannot open `/dev/kvm` (VIRT-09 fails). The user has decided against the ACL kept by a udev rule.

**Constraints.**

- The agent's container gets no `/dev/kvm`.
- How many KVM VMs run in parallel on the host must be configurable.
- The rules of `spec/ARCHITECTURE.md` hold. A change to that file is named here, never made.
- A plugin is independent of the others (rule 2), and the core names none (rule 1).
- An image fetch must not reach what the agent itself may not reach.

**Criteria, in this order.**

1. It works with Docker (Sysbox) on, whatever the host's group ID is.
2. What an escape from the VM reaches.
3. What the agent can still do, against its own QEMU today.
4. The limit holds, also when a broker or a run dies.
5. How many components change, and whether root's part has to be installed again.

**Method.** The code and `spec/` first. Then primary sources on Docker, runc, Sysbox, QEMU, KVM and cloud-init. This sandbox cannot open
`/dev/kvm` itself (it is #588), so nothing about KVM could be tried here: what only a run on a host settles becomes an `ASM` entry.
