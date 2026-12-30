**Feasibility:** no assumptions

# An update by `docker compose`, without a systemd unit of ours for the stack

Analysis of 2026-12-30. Builds on [compose-stack](../compose-stack/index.md) and [docker-stack](../docker-stack/index.md). It replaces compose-stack's
advice for root's unit ([05, R1](../compose-stack/findings/05-who-runs-compose.md)): that rested on the start at a boot, which Docker does itself once the mounts are on disk.

## Answer

**The user has decided** ([decisions](decisions.md)): the stack's mounts come from disk, no compose file is published, and **versions are `<major>.<minor>.<bugfix>`**. The major is set by hand; a minor changes an interface and needs a new compose file; a bugfix needs none. The file that `install-host.sh` writes names the version, and `install-host.sh` ends with `docker compose up -d`.

**Decided since, in the form that we had recommended** ([options](options.md#recommendation)):

- **Two tags for each image**: `1.4.2`, which stays, and `1.4`, which CI moves to the newest bugfix. The file names `1.4` ([08](findings/08-release-numbers.md#tags)). The first release is `0.1.0`.
- **A bugfix is this one command**, which fetches by itself since the file says `pull_policy: always` ([09](findings/09-version-on-host.md#automatic)). A restart or a boot fetches nothing, and nothing can in the background.

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
```

- **A minor or major** is the newest archive and `install-host.sh`; `./install.sh` too for whoever uses `run.sh`.
- **A minor is a change in a list of nine entries**: what `install-host.sh` puts on the host, and the services' contracts. **`src/interfaces/` is not that list.** Extracted has to be one table of about 25 lines ([10](findings/10-interfaces.md)).
- **No digest in the file**: with one [no bugfix arrives](findings/09-version-on-host.md#digest). A host can be pinned by hand.
- **The balance:** about −215 lines against today; −200 with `main`, −240 with one counter for all releases.

**The weak places:** a host on `1.4` gets no security updates once `1.5` is out, and is not told by the command. And a change in the form of an answer, in a chat event or inside an argument that a contract gives as `object` shows in no path; its author has to raise the minor by hand. No test and no check watches over that, by decision.

What else holds:

- **The stack's systemd unit goes**; only the Docker broker's two remain. The unit exists because `stack.py` mounts keys and directories under `/run`, which is empty after a boot. Mounted from disk, Docker brings the stack up by itself.
- **The price, accepted for a moving tag:** whoever can write to our registry gets the sandbox and its secrets at the next update, not the host. A bugfix by command has the same price.
- **Shown by the PoCs:** the mounts, the boot, the units, an update beside a running session, the web server last (ASM-80), the tag `main` (ASM-81). **Not run on the real stack: versions** (ASM-94 to ASM-98, ASM-100 to ASM-102).
- **One thing has to move first:** the agents' home copies lie where the agent service could lead the sandbox service's mount elsewhere ([why](findings/01-stack-py.md#homes)).
- **Not now:** the broker as a container (level 3), an image for each service. One shared base for the three images saves more.
- **OpenShell later:** the mounts from disk carry over whole.

## Open

- **For the user:** nothing. [The questions and answers](options.md#questions).
- **A web UI at an address that comes late**: its container starts last, decided and shown ([lab/051](../../lab/051-web-server-last/README.md)). After a boot at which the address comes late, the web UI stays down until the command is run again.
- **[A fault that nobody has explained](decisions.md#docker-init)**: two or three times one container did not start. A run on a real machine would settle it; the user goes on without one.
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
| [findings/08-release-numbers.md](findings/08-release-numbers.md) | the tags, how CI sets the versions, the weekly rebuild, what a major is, what of CI goes |
| [findings/09-version-on-host.md](findings/09-version-on-host.md) | the commands of each update, what "automatically" can mean, the digest, the balance, what of the second PoC carries over |
| [findings/10-interfaces.md](findings/10-interfaces.md) | what makes a release a minor: the list, what would have to be extracted, the risk of a path rule and the least guard |
| [affected-ids.md](affected-ids.md) | requirement IDs by level |
| [migration.md](migration.md) | what a migration must stop, disable, delete and move, in order |
| [experiments/compose.md](experiments/compose.md), [experiments/volumes-and-boot.md](experiments/volumes-and-boot.md), [experiments/fixed-tags.md](experiments/fixed-tags.md) | scripts and output |
| [sources.md](sources.md), [plan.md](plan.md) | sources and contradictions; question and criteria |
