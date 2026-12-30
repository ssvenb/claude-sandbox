**Feasibility:** no assumptions

# What the change touches

For shape V. Code and `spec/` at `3fe72bbc`.

## Components

| Component | Change |
|---|---|
| `plugins/virtualization` | the broker (`host/`), `plugin.py` starts and watches it, `bin/vm` on the agent's PATH, the recipe of `claude-sandbox-kvm`, the program in the VM's container, settings, briefing. Goes: `pass_feature("kvm")`, `KVM_DEVICE_GID`, `root-init.sh`'s group, most of QEMU from the agent's image (`qemu-utils` stays) |
| `src/services/sandbox` | `register_container` takes `reached`: an isolated network with the calling plugin's process |
| `src/broker`, `src/orchestration`, `install.sh`, `install-host.sh` | **none.** No root step, and no migration of the host |

The feature `kvm` stays in the port and the broker: the VM's container uses it.

## Requirements

| ID | What becomes of it |
|---|---|
| VIRT-05, VIRT-09 | replaced: the agent's container gets **no** `/dev/kvm`; it gets a `vm` command and `ssh vm` |
| VIRT-07 | QEMU ships in the VM's image, not in the agent's |
| VIRT-06 | stays, and grows: the start also stops where the VM's container cannot open the device |
| New, plugin | the VM's life, both limits and what happens at them, the image and its checks, the VM container's shape (security), logs |
| SBX-13, NET-03 | the third way `reached`; SBX-40's text beside them |
| SEC-107 | unchanged: it covers the plugin's process on one more network |

## Rules of `spec/ARCHITECTURE.md`

**It rests on** 1 to 3 (the core names no plugin, and `reached` is for all), 2 (nothing imported from gcp-vm), 17, 28, 36, 37 (the core ends the VM's container), 45 and 46.

**To be changed there, once the user says so** (nothing was changed):

- The root's section "The runs' networks": a row for the new network, its members and who can listen in on it. Its table and drawing list every network today.
- Rule 46 names "one for each container beside it". The new network is one of these with a second member; a half-sentence would do.
- `src/services/sandbox/spec/ARCHITECTURE.md`: `reached` in "What a plugin may ask of the runtime port", and the plugin's process among the callers of `register_container`.
- `plugins/virtualization` has no `ARCHITECTURE.md`; one like gcp-vm's would be new.

**A contradiction found:** rule 37 says that a plugin "has no removal of its own", while SBX-43 lets it `workload.remove` a container tied to its run. The design avoids the question: `vm down` has QEMU quit,
and the container goes by itself (`cleanup`). Only the watch for a dead broker needs the removal.

**Code shared with gcp-vm.** The `vm` command and the relay are nearly the same, but plugins share only core mechanisms (rule 2, rule 5). First write it twice;
moving the relay to the core is a later question. Both plugins put `vm` on the PATH and `Host vm` into the SSH configuration: **with both on they collide.** So this one
needs another name (`kvm up`, `ssh kvm`, say), or the run must refuse the pair. A plugin may not look for the other (rule 2), so another name is the clean way.

## Splitting the work

| Part | Needs | Useful alone |
|---|---|---|
| 0. PoC of ASM-85, ASM-86, ASM-87 | a host with KVM and the broker | decides whether to go on |
| 1. `reached` in the sandbox service | 0 | yes, a mechanism of the core with its tests |
| 2. The broker with one default image, one VM for each run, the host's limit; `/dev/kvm` leaves the agent's container | 1 | **closes #588** |
| 3. `--image`, `--user-data`, `--iso`, console | 2 | yes |
| 4. Several VMs for a run, nested KVM, idle deletion | 2 | yes |

Each part stays in one component, as `CLAUDE.md` asks.
