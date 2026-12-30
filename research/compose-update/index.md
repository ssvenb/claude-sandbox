**Feasibility:** no assumptions

# An update by `docker compose`, without a systemd unit of ours for the stack

Analysis of 2026-12-30. Builds on [compose-stack](../compose-stack/index.md) and [docker-stack](../docker-stack/index.md). It replaces compose-stack's
advice for root's unit ([05, R1](../compose-stack/findings/05-who-runs-compose.md)): that rested on the start at a boot, which Docker does itself once the mounts are on disk.

## Answer

**The user has decided** ([decisions](decisions.md)): the stack's mounts come from disk, no compose file is published, and **each release has a fixed version tag, never moved; the images update with the compose file**. That took the place of the moving tag `main`, after the PoC showed that new images on an older file fail while the command looks like a success.

**We recommend** ([options](options.md#recommendation)), for the user to decide:

- **CI numbers the releases by its own run number**, `v2773`: nothing to keep or type, the weekly rebuilds included ([08](findings/08-release-numbers.md)).
- **The compose file names the tag**, and `install-host.sh` writes it from the release's archive ([09](findings/09-version-on-host.md)). An update is the newest archive, `install-host.sh`, and

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
```

- **What it buys:** file, images and broker are of one release, so the host needs no check, and nobody has to know a version. It rests on CI releasing no image of older inputs, [one comparison in the weekly build](findings/08-release-numbers.md#weekly). About −240 lines against today, against −200 with `main`.
- **What it costs:** an update is no longer one command, and **makes every container anew**, since Compose goes by the image's name too ([tried](experiments/fixed-tags.md#f2)).

What else holds:

- **The stack's systemd unit goes**; only the Docker broker's two remain. The unit exists because `stack.py` mounts keys and directories under `/run`, which is empty after a boot. Mounted from disk, Docker brings the stack up by itself.
- **The price, accepted for a moving tag:** whoever can write to our registry gets the sandbox and its secrets at the next update, not the host. ghcr.io cannot lock a tag; [the digest behind it](findings/09-version-on-host.md#digest) would take the price away.
- **Shown by the PoCs:** the mounts, the boot, the units, an update beside a running session, the web server last (ASM-80), the tag `main` (ASM-81). **Not run on the real stack: fixed tags** (ASM-94 to ASM-98).
- **One thing has to move first:** the agents' home copies lie where the agent service could lead the sandbox service's mount elsewhere ([why](findings/01-stack-py.md#homes)).
- **Not now:** the broker as a container (level 3), an image for each service. One shared base for the three images saves more.
- **OpenShell later:** the mounts from disk carry over whole.

## Open

- **For the user:** [seven questions](options.md#questions), the first two of weight: does the file name the version, and does it name the digests too?
- **A web UI at an address that comes late**: its container starts last, decided and shown ([lab/051](../../lab/051-web-server-last/README.md)). After a boot at which the address comes late, the web UI stays down until the command is run again.
- **[A fault that nobody has explained](decisions.md#docker-init)**: two or three times one container did not start. A run on a real machine would settle it.
- **Untested besides:** an installation from a clone, a migration while a run is open, a real machine; ASM-61 to ASM-64.

## Pages

| Page | What it says |
|---|---|
| [decisions.md](decisions.md) | what the user has decided, what of the first PoC carries over to it, the unexplained fault |
| [options.md](options.md) | the levels compared, the balance in lines, the recommendation without and with OpenShell, questions for the user, the PoCs' verdicts |
| [findings/01-stack-py.md](findings/01-stack-py.md) | all that `stack.py up` does, and what takes its place |
| [findings/02-mechanisms.md](findings/02-mechanisms.md) | the file from a registry, the guard, a preparing container, what was rejected |
| [findings/03-boot-and-restart.md](findings/03-boot-and-restart.md) | a boot, a late address, `make-way` and `back` |
| [findings/04-broker-container.md](findings/04-broker-container.md) | level 3: security, contradicted requirements, work |
| [findings/05-image-per-service.md](findings/05-image-per-service.md) | sizes, restarts, cost |
| [findings/06-openshell.md](findings/06-openshell.md) | what carries over, what would be thrown away |
| [findings/07-late-address.md](findings/07-late-address.md) | why a loop in the web server's image cannot help, and what can |
| [findings/08-release-numbers.md](findings/08-release-numbers.md) | how CI could number releases by itself, and what of CI goes |
| [findings/09-version-on-host.md](findings/09-version-on-host.md) | where the version lives on the host, an update's commands, the balance, what of the second PoC carries over |
| [affected-ids.md](affected-ids.md) | requirement IDs by level |
| [migration.md](migration.md) | what a migration must stop, disable, delete and move, in order |
| [experiments/compose.md](experiments/compose.md), [experiments/volumes-and-boot.md](experiments/volumes-and-boot.md), [experiments/fixed-tags.md](experiments/fixed-tags.md) | scripts and output |
| [sources.md](sources.md), [plan.md](plan.md) | sources and contradictions; question and criteria |
