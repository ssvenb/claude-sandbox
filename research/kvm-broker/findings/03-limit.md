**Feasibility:** open

# The limit of parallel VMs

Code at `3fe72bbc`; [sources](../sources.md) accessed 2026-12-30.

## Where it is configured

| Setting | Scope | Default (proposed) | Why there |
|---|---|---|---|
| `hostVms`: VMs at once over all runs | `system` (`settings.json`, this machine's) | 2 | it is about the machine. A project's plugin may have a system setting: github's `resolveRole` does |
| `vms`: VMs at once in one run | `project` | 1 | a project's need |
| `cpus`, `memoryGb`, `diskGb` of a VM | `project` | 2, 4, 20 | without them a count says nothing about load |

- **"The host" is the user's sandbox.** There is one stack for a machine (STK-18), and the plugin data service is that stack's. VMs that others start beside it are not counted.
- **A system setting does not switch the plugin on**: `configured()` leaves these out (`src/interfaces/plugin/host/plugins.py`), while PLG-04 names only the project's, group's and role's file.
- **A limit for each project group** is possible later: a claim would carry the group's name. A setting has one scope (CFG-18), so it would be a third setting.
- **A running broker keeps the number it was started with.** A change counts for new runs. To apply it at once is not worth a mechanism.

## At the limit: refuse, and say so

`vm up` exits 3 as gcp-vm's does for a full quota, naming which limit is reached. `vm quota` says whether there is room. `vm up --wait SECONDS`
asks again with a random pause. **No queue:** it needs an order that survives dead brokers, and an agent can do other work meanwhile.

## The race between brokers

Brokers share only the plugin data service. It has put, get, list, remove and append, and **no** conditional put (`PluginData`). So:

1. The broker first puts an entry of its **run**. `data.runs()` tells only of runs with one (DATA-13).
2. It puts a claim as the plugin's own entry, `vms/<RUN_ID>/<n>`.
3. It lists `vms/` and counts the claims whose run is open.
4. Over the limit: it removes its claim and refuses. Otherwise it starts the VM.

**This never exceeds the limit** (inference, confidence high): each broker writes before it reads, and the service is one process that answers
after it has kept. Of two that race, the later writer sees both claims. Both may withdraw although one had room, so a refused claim is tried twice more after a
random pause. Ranking the claims by name instead is **wrong**: a claim that comes later but sorts first would win too. ASM-86 tests it.

The same step in the Docker broker, a cap on containers with `kvm`, would hold against a plugin gone bad too. It costs a change to root's part, and
plugins are trusted (SEC-28). Not now.

## What is left over

| Dies | What happens | What is needed |
|---|---|---|
| The VM, or the guest powers off | its container ends | the broker inspects it and removes the claim |
| The broker alone | the VM container goes on, its claim counts, nobody can reach it | `plugin.py` watches the broker, as gcp-vm's does, and removes container and claim |
| The run | the sandbox service removes tied containers at once (SBX-14) | nothing; the claim no longer counts, since the run is not open |
| The sandbox service meanwhile | it removes them as it starts again (SBX-15) | nothing |
| The host | all containers are gone | nothing; a resumed run's broker removes its own old claims first |

**No sweep is needed**, unlike gcp-vm's (VM-83): a VM here cannot outlive its container, and the core removes that.

**Small gaps, accepted:** a run counts as closed some seconds after its connections went (SVC-34), and its container may go a little before or after.
For those seconds one VM too many can run.

**Idle VMs hold a place.** gcp-vm logs in and counts processes (VM-80), which an agent's own image may not allow. Instead: delete after 30 minutes without a
connection and with almost no CPU time used by QEMU. A setting can turn it off.

## A count does not protect the memory

QEMU's documentation says its worst-case memory use "should be considered effectively unbounded" and asks the host to take countermeasures (qemu-sec). The sandbox sets
no memory limit on any container (`create_body`). Two bounds need no change to the core:

- `RLIMIT_AS` for the QEMU process, the guest's memory plus a fixed allowance: ASM-89.
- Before `vm up`, the broker reads `MemAvailable` and refuses if the VM would not fit. Containers see the host's `/proc/meminfo`. This is a courtesy, not a guarantee.

This machine shows the need: 22 GiB in all, 7 GiB available when read on 2026-12-30.

## Assumptions

ASM-86 (the claims never exceed the limit), ASM-89 (the memory bound works).
