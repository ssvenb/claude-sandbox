**Feasibility:** open

# After a boot, and around Docker's restart, without a unit of ours

## A boot

**Docker's restart policy is enough** for a container whose mounts are on disk ([E4](../experiments/volumes-and-boot.md#e4), [restart-doc]). `unless-stopped`, which the stack has already,
brings it back after a boot and after Docker's restart.

| | At a boot | Then |
|---|---|---|
| Services, drivers, `jobs`, `sweep` | up by themselves | ready once they reach each other |
| `sandbox` | needs `/run/claude-sandbox`, which the broker's socket unit makes | **Inference:** sockets come before `sockets.target`, that before `basic.target`, and `docker.service` after it ([systemd]), so the directory is there first. ASM-55 tests it |
| web server at a VPN's address | **stays down**, also once the address is there | the broker's loop starts it (ASM-56); the broker runs as soon as the sandbox service has connected to it |
| order | all at once | harmless: no run is open after a boot |

One change for the user: a container that somebody stopped by hand stays stopped after a boot. Today the unit would start it.

## `make-way` and `back`

install-host.sh removes the stack's containers so that Sysbox installs and Docker restarts, then brings them back (INST-151, INST-154).

| Today | Then |
|---|---|
| looks that no other container runs | stays |
| `systemctl stop` of the unit, a note, containers removed | a **snapshot** first: `docker compose … config`, on disk and readable by root alone; then `rm --stop --force`. The snapshot is the note |
| `back`: the unit started | `up` from the snapshot, with the profiles of `.env`, then it is deleted |

The snapshot is needed at level 2: the usual command would fetch **another release**, or fail without the registry. A container that came back from it is not made anew by the next usual command
([E1b](../experiments/compose.md#e1b)). A cut-short run is made good by the next run of install-host.sh. **Lost:** today a boot makes it good too; without the unit, removed containers do not come back by themselves.

## Assumptions

| ID | In short |
|---|---|
| ASM-55 | after a real boot all containers run, without a login and without our unit |
| ASM-56 | the broker's loop starts the web server alone once its address is there |
| ASM-59 | Sysbox installs in between, and the stack comes back from the snapshot |

**Confidence:** high for Docker's part, medium for the order with systemd, which did not take part.
