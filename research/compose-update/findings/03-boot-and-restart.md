**Feasibility:** doable

# After a boot, and around Docker's restart, without a unit of ours

## A boot

**Docker's restart policy is enough** for a container whose mounts are on disk ([E4](../experiments/volumes-and-boot.md#e4), [restart-doc]). `unless-stopped`, which the stack has already,
brings it back after a boot and after Docker's restart.

**Shown with the real stack** ([lab/042](../../../lab/042-boot-without-unit/README.md)): on a stand-in host all 12 containers were healthy 7 to 9 s after each of 5 boots, and 2 s after `systemctl restart docker`; in a virtual machine with its own kernel, after `systemctl reboot`, all were healthy
before anybody logged in. **No unit of ours is there but the broker's two**, on a new machine and on a migrated one ([lab/043](../../../lab/043-no-other-unit/README.md)).

| | At a boot | Then |
|---|---|---|
| Services, drivers, `jobs`, `sweep` | up by themselves | ready once they reach each other |
| `sandbox` | needs `/run/claude-sandbox`, which the broker's socket unit makes | **Inference:** sockets come before `sockets.target`, that before `basic.target`, and `docker.service` after it ([systemd]), so the directory is there first. Seen so: the socket was up about 4 s before Docker, in the virtual machine 29 s ([lab/042](../../../lab/042-boot-without-unit/README.md)) |
| web server at a VPN's address | **stays down**, also once the address is there | the broker's loop starts it, or a sysctl makes that needless ([below](#late)); without both, [a command](07-late-address.md) |
| order | all at once | harmless: no run is open after a boot |

One change for the user: a container that somebody stopped by hand stays stopped after a boot. Today the unit would start it.

<a id="late"></a>
## A late address

**Fact** ([lab/046](../../../lab/046-late-address/README.md)). After a boot the broker's loop had the web server running 20 s after the address came, and touched nothing else (ASM-56). But the assumption does not cover **an update while the address is away: Compose stops at the web server's error and leaves 8 containers down**,
the sandbox service among them, also after the address has come. The first start does the same. Today `stack.py` leaves out the web server alone.

| Way | A boot without the address | An update without it | Lines | Price |
|---|---|---|---|---|
| **`net.ipv4.ip_nonlocal_bind=1`** in `/etc/sysctl.d`, written only where an address is given | all healthy; the web UI answered 1 s after the address came | all healthy | about 3; the loop goes too | any program of the machine may bind an address that the machine does not have |
| The broker's loop | the web server comes by itself | **8 containers down**, unless more is written | 13 and more | |
| Neither | the web server stays down until the command is run again | 8 containers down until it is run again with the address there | 0 | gives up STK-31 |

**The user has decided for neither of the first two** ([decisions](../decisions.md)). The web server's container starts last instead ([lab/076](../../../lab/076-web-server-last/README.md)); why a loop in its image cannot help: [07](07-late-address.md).

## `make-way` and `back`

install-host.sh removes the stack's containers so that Sysbox installs and Docker restarts, then brings them back (INST-151, INST-154).

| Today | Then |
|---|---|
| looks that no other container runs | stays |
| `systemctl stop` of the unit, a note, containers removed | a **snapshot** first: `docker compose … config`, on disk and readable by root alone; then `rm --stop --force`. The snapshot is the note |
| `back`: the unit started | `up` from the snapshot, with the profiles of `.env`, then it is deleted |

**Both ways work** ([lab/047](../../../lab/047-docker-restart-sysbox/README.md)): Sysbox's real package installs once the containers are gone, and all 12 come back healthy, from the snapshot without the registry in 13 s, by the usual command in 10 s.
**Simpler, and recommended: no snapshot** (about 5 lines instead of 25). Sysbox is installed once on a machine. For the build cache Docker is only restarted, and nothing has to be removed.
The check that no other container runs stays in both cases: Docker's restart would end an open run.

A snapshot matters only with a published file: there the usual command fetches **the newest release**, or fails without the registry. A container that came back from it is not made anew by the next usual command
([E1b](../experiments/compose.md#e1b)). A cut-short run is made good by the usual command, which install-host.sh should then name. **Lost:** today a boot makes it good too; without the unit, removed containers do not come back by themselves.

**Open:** for the decided path the lab's copy of the product has both without the unit ([decided.py](../../../lab/level2/decided.py)), but **neither was run in that form**. lab/047 ran them with a published file.

## Assumptions

| ID | In short |
|---|---|
| ASM-55 | after a real boot all containers run, without a login and without our unit: `doable` ([lab/042](../../../lab/042-boot-without-unit/README.md)). The 120 s were measured on the stand-in host alone |
| ASM-56 | the broker's loop starts the web server alone once its address is there: `doable` ([lab/046](../../../lab/046-late-address/README.md)), after a boot; not an update without the address |
| ASM-59 | Sysbox installs in between, and the stack comes back from the snapshot: `doable` ([lab/047](../../../lab/047-docker-restart-sysbox/README.md)) |

**Confidence:** high, on stand-in hosts and one emulated virtual machine; no physical machine was tried.
