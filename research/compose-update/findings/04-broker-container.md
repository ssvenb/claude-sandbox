**Feasibility:** open

# Level 3: the Docker broker as a container

## In short

**It can be done, and it buys little.** The command is the same as at level 2. What it adds is that a broker change needs no `install-host.sh`, and that the last two
units go. It costs the rule that no container has Docker's socket, and four pieces of work.

## The security trade-off

| | Root's process today | A container with the socket |
|---|---|---|
| Power | root | **the same.** With the socket alone and no capability it read the host's `/etc/shadow` ([E6](../experiments/volumes-and-boot.md#e6)) |
| If its code has a hole | root on the host | the same |
| Where its code comes from | root's copy, changed only by `sudo ./install-host.sh` | the registry, at each update |
| A slip in the compose file | the test for STK-14 refuses any socket, host mount or capability | the test needs an exception, and a second container could slip through it |

**Inference (high confidence):** the third row is no loss *compared with level 2*. There the registry's file already decides what root's Docker runs. It is a loss compared with today and with
level 1. The security is lost **on the way there**: from today to 1 the sandbox's secrets, from 1 to 2 the host; from 2 to 3 nothing more ([options](../options.md#who-becomes-root)).

## Which requirements it contradicts as written

| ID | What it says | Conflict |
|---|---|---|
| STK-14 | no container has Docker's socket, a capability, or a mount that is not listed | the broker needs the socket, root's directory and the socket directories; `SYS_ADMIN` and shared mounts too, unless the staging goes |
| SEC-110 | the stack's containers run as the user, not as root, without a capability | it runs as root |
| SEC-111 | the broker's socket is the one unix socket that crosses into a container | Docker's own would too |
| SEC-108, SEC-109, SEC-124 | root's program acts on root's file and hands out the secrets | the wording: "root's program" becomes a container that has the secrets' directory |
| SEC-123 | the stack's socket is mounted into no container | the broker's container makes it and has it |
| INST-158 | the units are the broker's and the stack's | none is left |

Rules 28, 33 and 45 and the picture in "Host processes" of ARCHITECTURE.md say the same and would change with them, on the user's word only. SEC-17 stays met: the user is not in the `docker` group.

## The work

1. **Mounts for the runs.** The broker checks a path and mounts it for Docker. In a container that needs `SYS_ADMIN` and `rshared` ([E6](../experiments/volumes-and-boot.md#e6)). A volume's
   subpath cannot replace it as it stands: these paths lie where a container can write, and Docker follows a link inside the volume ([E2b](../experiments/volumes-and-boot.md#e2b)).
2. **No socket activation.** The broker makes its own sockets, which it can already (`listener()`), in directories shared with the host for run.sh.
3. **Its own replacement.** Today a new broker leaves running `docker` clients alone (`KillMode=process`). A replaced container ends them, so commands in a run and image builds break off.
   Attachments come back by their count (RTM-16).
4. **Who brings up the stack when an option changes?** The broker would replace itself in the middle. A one-shot container or the host's command has to do it.

The kernel's word on the caller is no obstacle: a container's process shows its uid at the socket ([lab/001](../../../lab/001-peercred/README.md)); the other direction, a host process at a container's socket, is part of ASM-61.

## What still needs the host

"Everything" is not everything: Docker, Sysbox, Docker's settings, and **`run.sh` with its Python environment** stay on the host at every level.

## Assumptions

| ID | In short |
|---|---|
| ASM-61 | the broker does its work from a container |
| ASM-62 | replacing it does not end or garble a session |
