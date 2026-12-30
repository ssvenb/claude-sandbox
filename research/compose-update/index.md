**Feasibility:** no assumptions

# One `docker compose` command for an update

Analysis of 2026-12-30. Builds on [compose-stack](../compose-stack/index.md) and [docker-stack](../docker-stack/index.md). It replaces compose-stack's
advice for root's unit ([05, R1](../compose-stack/findings/05-who-runs-compose.md)): that rested on the start at a boot, which Docker does itself once the mounts are on disk.

## Answer

**It can be done, and the stack's own systemd unit can go**: the PoC ran the real stack so ([lab/040 to 049](options.md#assumptions)), with no unit of ours left but the Docker broker's two. **By the user's aim, a simpler project, we recommend its first half only, for the user to decide:** the stack's mounts from disk, and no published compose file for now.

- **Why the unit exists:** `stack.py` mounts keys and directories under `/run`, which is empty after a boot. Mounted from disk, Docker brings the stack up by itself.
- **The balance:** mounts from disk about −150 lines overall. With the compose file published (level 2) about −80, and two ways to get the file, since an install from a clone still renders its own.
- **What the first half does not bring:** the one command for an update. That stays the archive and `./install.sh`. Level 2 brings it:

  ```bash
  sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
  ```

- **The price of level 2 besides:** today our registry alone decides nothing, since the digests come with the release. Then whoever can write to it gets root on the host at the next update.
- **One thing has to move first:** the agents' home copies lie where the agent service could lead the sandbox service's mount elsewhere ([why](findings/01-stack-py.md#homes)).
- **Level 3** (the broker as a container) adds little for the most work. The broker's two units stay for now.
- **An image for each service** is not needed for this and draws no new boundary. One shared base for the three images saves more.
- **OpenShell later:** the first half carries over whole; the published file would fit such a move and can come with it.

## Open for the user

1. Publish the compose file, or not.
2. A late published address: a sysctl line, the broker's loop, or neither.
3. Whether the port check (STK-17) and the removal of foreign containers with our label (SEC-121) may go. Both are promised behaviour, and the balance counts them as gone.

[The questions with our recommendations](options.md#questions). **Untested:** publishing to ghcr.io from CI (ASM-57), level 2 from a clone, a migration while a run is open; ASM-61 to ASM-64.

## Pages

| Page | What it says |
|---|---|
| [options.md](options.md) | the levels compared, the balance in lines, the recommendation without and with OpenShell, questions for the user, the PoC's verdicts |
| [findings/01-stack-py.md](findings/01-stack-py.md) | all that `stack.py up` does, and what takes its place |
| [findings/02-mechanisms.md](findings/02-mechanisms.md) | the file from a registry, the guard, a preparing container, what was rejected |
| [findings/03-boot-and-restart.md](findings/03-boot-and-restart.md) | a boot, a late address, `make-way` and `back` |
| [findings/04-broker-container.md](findings/04-broker-container.md) | level 3: security, contradicted requirements, work |
| [findings/05-image-per-service.md](findings/05-image-per-service.md) | sizes, restarts, cost |
| [findings/06-openshell.md](findings/06-openshell.md) | what carries over, what would be thrown away |
| [affected-ids.md](affected-ids.md) | requirement IDs by level |
| [migration.md](migration.md) | what a migration must stop, disable, delete and move, in order |
| [experiments/compose.md](experiments/compose.md), [experiments/volumes-and-boot.md](experiments/volumes-and-boot.md) | scripts and output |
| [sources.md](sources.md), [plan.md](plan.md) | sources and contradictions; question and criteria |
