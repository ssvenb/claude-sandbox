**Feasibility:** no assumptions

# One `docker compose` command for an update

Analysis of 2026-12-30. Builds on [compose-stack](../compose-stack/index.md) and [docker-stack](../docker-stack/index.md). It replaces compose-stack's
advice for root's unit ([05, R1](../compose-stack/findings/05-who-runs-compose.md)): that rested on the start at a boot, which Docker does itself once the mounts are on disk.

## Answer

**It can be done, and the stack's own systemd unit can go. Recommended is level 2**: the images and the compose file arrive together, the Docker broker stays as it is.

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
```

- **Why the unit exists:** `stack.py` mounts keys and directories under `/run`, which is empty after a boot. Mounted from disk, Docker brings the stack up by itself.
- **The compose file can come from a registry.** Root's small local file includes it. Tried: it asks nothing, changes only what differs, and a release that needs a newer host part says so before it touches anything.
- **The price:** today our registry alone decides nothing, since the digests come with the release. With one command that fetches the newest, whoever can write to the registry gets the sandbox with its secrets (level 1), or root on the host too (level 2).
  Digests brought by hand keep today's safety, and make an update two steps. **This is the user's to decide.**
- **One thing has to move first:** the agents' home copies lie where the agent service could lead the sandbox service's mount elsewhere ([why](findings/01-stack-py.md#homes)).
- **Level 3** (the broker as a container) adds little for the most work. The broker's two units stay for now.
- **An image for each service** is not needed for this and draws no new boundary. One shared base for the three images saves more.
- **OpenShell later:** level 2 makes it easier, as OpenShell is deployed the same way. The broker in a container and images by service are not worth building before that is decided.

Compose's part was tried with stand-ins. Our real containers and a real boot were not: ASM-54 to ASM-65, in [the order given](options.md#assumptions).

## Pages

| Page | What it says |
|---|---|
| [options.md](options.md) | the three levels compared, the recommendation without and with OpenShell, questions for the user |
| [findings/01-stack-py.md](findings/01-stack-py.md) | all that `stack.py up` does, and what takes its place |
| [findings/02-mechanisms.md](findings/02-mechanisms.md) | the file from a registry, the guard, a preparing container, what was rejected |
| [findings/03-boot-and-restart.md](findings/03-boot-and-restart.md) | a boot, `make-way` and `back` |
| [findings/04-broker-container.md](findings/04-broker-container.md) | level 3: security, contradicted requirements, work |
| [findings/05-image-per-service.md](findings/05-image-per-service.md) | sizes, restarts, cost |
| [findings/06-openshell.md](findings/06-openshell.md) | what carries over, what would be thrown away |
| [affected-ids.md](affected-ids.md) | requirement IDs by level |
| [migration.md](migration.md) | what an existing installation has to lose |
| [experiments/compose.md](experiments/compose.md), [experiments/volumes-and-boot.md](experiments/volumes-and-boot.md) | scripts and output |
| [sources.md](sources.md), [plan.md](plan.md) | sources and contradictions; question and criteria |
