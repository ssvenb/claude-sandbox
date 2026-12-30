**Feasibility:** no assumptions

# One `docker compose` command for an update

Analysis of 2026-12-30. Builds on [compose-stack](../compose-stack/index.md) and [docker-stack](../docker-stack/index.md). It replaces compose-stack's
advice for root's unit ([05, R1](../compose-stack/findings/05-who-runs-compose.md)): that rested on the start at a boot, which Docker does itself once the mounts are on disk.

## Answer

**The user has decided** ([decisions](decisions.md)): the stack's mounts come from disk, its images by moving tags, and no compose file is published. An update is

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d --pull always
```

- **What it covers:** new images. A release that changes the compose file still needs `install-host.sh`, and the command does not say so.
- **The stack's systemd unit goes**; only the Docker broker's two remain. The unit exists because `stack.py` mounts keys and directories under `/run`, which is empty after a boot. Mounted from disk, Docker brings the stack up by itself.
- **The price, accepted:** whoever can write to our registry gets the sandbox and its secrets at the next update, not the host.
- **Shown by the PoC:** the mounts, the boot, the units, an update beside a running session. **Not run: tags in place of digests** (ASM-81). [What carries over](decisions.md#carries-over).
- **One thing has to move first:** the agents' home copies lie where the agent service could lead the sandbox service's mount elsewhere ([why](findings/01-stack-py.md#homes)).
- **Not now:** the broker as a container (level 3), an image for each service. One shared base for the three images saves more.
- **OpenShell later:** the mounts from disk carry over whole.

## Open for the user

**Which moving tag**: `main`, which CI moves today, or one for each template version, which we propose. With `main` a host whose compose file is older can get images that do not fit it; with the other it gets nothing new until `install-host.sh` has run. [Compared](options.md#which-tag).

**A web UI at an address that comes late.** The user wants neither a sysctl nor the broker's loop, and asked for a retry loop in the web server's image. [That cannot help](findings/07-late-address.md): Docker binds the address before anything in the container runs. We recommend to start that container last, so that it alone stays down, and to run
the command again; a small PoC first (ASM-80). Two smaller questions are in [options](options.md#questions).

**Untested besides:** an installation from a clone, a migration while a run is open; ASM-61 to ASM-64.

## Pages

| Page | What it says |
|---|---|
| [decisions.md](decisions.md) | what the user has decided, and what of the PoC carries over to it |
| [options.md](options.md) | the levels compared, the balance in lines, the recommendation without and with OpenShell, questions for the user, the PoC's verdicts |
| [findings/01-stack-py.md](findings/01-stack-py.md) | all that `stack.py up` does, and what takes its place |
| [findings/02-mechanisms.md](findings/02-mechanisms.md) | the file from a registry, the guard, a preparing container, what was rejected |
| [findings/03-boot-and-restart.md](findings/03-boot-and-restart.md) | a boot, a late address, `make-way` and `back` |
| [findings/04-broker-container.md](findings/04-broker-container.md) | level 3: security, contradicted requirements, work |
| [findings/05-image-per-service.md](findings/05-image-per-service.md) | sizes, restarts, cost |
| [findings/06-openshell.md](findings/06-openshell.md) | what carries over, what would be thrown away |
| [findings/07-late-address.md](findings/07-late-address.md) | why a loop in the web server's image cannot help, and what can |
| [affected-ids.md](affected-ids.md) | requirement IDs by level |
| [migration.md](migration.md) | what a migration must stop, disable, delete and move, in order |
| [experiments/compose.md](experiments/compose.md), [experiments/volumes-and-boot.md](experiments/volumes-and-boot.md) | scripts and output |
| [sources.md](sources.md), [plan.md](plan.md) | sources and contradictions; question and criteria |
