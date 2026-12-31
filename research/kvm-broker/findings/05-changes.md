**Feasibility:** no assumptions

# What the change touches

For shape V. Code and `spec/` at `3fe72bbc`.

## Components

| Component | Change |
|---|---|
| `plugins/virtualization` | the broker (`host/`), `plugin.py` starts and watches it, `bin/kvm` on the agent's PATH, the recipe of `claude-sandbox-kvm`, the program in the VM's container, settings, briefing. Goes: `pass_feature("kvm")`, `KVM_DEVICE_GID`, `root-init.sh`'s group, most of QEMU from the agent's image (`qemu-utils` stays) |
| `plugins/gcp-vm` | its command and SSH host are renamed, [a change of its own](#the-commands-names) |
| `src/services/sandbox` | `register_container` takes `reached`: an isolated network with the calling plugin's process |
| `src/broker` | none for the device. **Probably one for forwarding** ([below](#the-vms-container-is-on-two-networks)), and then root's copy is installed anew with `sudo ./install-host.sh` |
| `src/orchestration`, `install.sh`, `install-host.sh` | none in their code |

The feature `kvm` stays in the port and the broker: the VM's container uses it.

## Requirements

| ID | What becomes of it |
|---|---|
| VIRT-05, VIRT-09 | replaced: the agent's container gets **no** `/dev/kvm`; it gets a `kvm` command and `ssh kvm` |
| VIRT-07 | QEMU ships in the VM's image, not in the agent's |
| VIRT-06 | stays, and grows: the start also stops where the VM's container cannot open the device |
| New, plugin | the VM's life, both limits and what happens at them, the image and its checks, the VM container's shape (security), logs |
| SBX-13, NET-03 | the third way `reached`; SBX-40's text beside them |
| SEC-107 | its text stays, and covers the plugin's process on one more network. It does **not** cover the VM's container, which is none of SEC-110's kinds |
| New, security | the VM's container, on two networks, forwards no packet from one to the other, and drops one whose source is not of the network it came in on |

## The VM's container is on two networks

Its outbound network and `reached`. An earlier version of this page called SEC-107 "unchanged" and missed this container.

- **Fact.** SEC-107 holds for "a container of SEC-110": the stack's, a run's, an executor's, a plugin's process's. The Docker broker sets `ip_forward=0` and `rp_filter=1` for its own kinds alone
  (`CONFINED`, `create_body`, `src/broker/sandbox_api.py`), and `sandbox.create` has no field to ask for them.
- **Fact.** A container made without them has `ip_forward` 1 and `rp_filter` 2 and cannot change them ([E1](../experiments/e1-ip-forward.md), in a nested Docker). So the VM's program cannot keep the new requirement itself.
- **Inference, confidence medium-high.** To keep it, the Docker broker has to set both, best for every container that is on more than one network. That is small, but it is root's part. It also takes away
  one of V's advantages over P, "no change to the Docker broker"; the others stand.
- **How much is at risk without it** (inference, not tried): little, since neither the guest nor the plugin's process can set a route. It is a second wall, as SEC-107 is.
- **Not covered by it:** QEMU's user networking makes the guest's connections from the container itself, so the guest can connect to the plugin's process over `reached`. There the secret of SBX-39 guards the port;
  better, the process does not listen at its address on `reached`.

## Rules of `spec/ARCHITECTURE.md`

**It rests on** 1 to 3 (the core names no plugin, and `reached` is for all), 2 (nothing imported from gcp-vm), 17, 28, 36, 37 (the core ends the VM's container), 45 and 46.

**To be changed there, once the user says so** (nothing was changed):

- The root's section "The runs' networks": a row for the new network, its members and who can listen in on it. Its table and drawing list every network today.
- Rule 46 names "one for each container beside it". The new network is one of these with a second member; a half-sentence would do.
- `src/services/sandbox/spec/ARCHITECTURE.md`: `reached` in "What a plugin may ask of the runtime port", and the plugin's process among the callers of `register_container`.
- `plugins/virtualization` has no `ARCHITECTURE.md`; one like gcp-vm's would be new.

**A contradiction found:** rule 37 says that a plugin "has no removal of its own", while SBX-43 lets it `workload.remove` a container tied to its run. The design avoids the question: `kvm down` has QEMU quit,
and the container goes by itself (`cleanup`). Only the watch for a dead broker needs the removal.

**Code shared with gcp-vm.** The command and the relay are nearly the same, but plugins share only core mechanisms (rule 2, rule 5). First write it twice;
moving the relay to the core is a later question.

## The commands' names

**Decided by the user (2026-12-31):**

| Plugin | Command | SSH |
|---|---|---|
| virtualization (this broker) | `kvm` | `ssh kvm` |
| gcp-vm | `gcp`, today `vm` | `ssh gcp`, today `ssh vm` |

So the two do not collide when both are on, and neither has to look for the other (rule 2). The new broker does not need gcp-vm's renaming first. It is a change of its own: gcp-vm's `bin/vm`, its SSH configuration,
its briefing and tests, the stack test `tests/real/acceptance/stack/test_stack_gcp_vm.py`, and the requirements that name `vm` (VM-60, VM-61, VM-76 and others in `plugins/gcp-vm/spec/`). These pages call gcp-vm's command by today's name where they cite its code.

## Splitting the work

| Part | Needs | Useful alone |
|---|---|---|
| 0. PoC | [done](../lab-verdicts.md), on an emulated host and [with KVM on a real CPU](../lab-verdicts.md#the-rerun), not on a bare host | nothing found speaks against going on: ASM-85 is confirmed, and no guest brought the real CPU's host down |
| Beside these: gcp-vm's command becomes `gcp` | nothing | yes |
| 1. `reached` in the sandbox service; no forwarding in its containers, in the Docker broker, as a change of its own | 0 | yes, a mechanism of the core with its tests |
| 2. The broker with one default image, one VM for each run, the host's limit; `/dev/kvm` leaves the agent's container | 1 | **closes #588** |
| 3. `--image`, `--user-data`, `--iso`, console | 2 | yes |
| 4. Several VMs for a run, idle deletion | 2 | yes |

Each part stays in one component, as `CLAUDE.md` asks; part 1 is two changes, one for each of its components.
