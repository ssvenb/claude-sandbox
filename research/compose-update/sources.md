**Feasibility:** no assumptions

# Sources

All accessed 2026-12-30. The repository is read at `3fe72bbc`.

| Name | Source |
|---|---|
| oci-doc | https://docs.docker.com/compose/how-tos/oci-artifact/ (read in https://github.com/docker/docs, `content/manuals/compose/how-tos/oci-artifact.md`) |
| oci-src | https://github.com/docker/compose at `051fa5e1`: `pkg/remote/oci.go`, `internal/publish/publish.go`, `cmd/compose/options.go`; `oci.go` first in v2.22.0 |
| compose-rel | https://github.com/docker/compose/releases: v2.23.0, v2.34.0 (#12629, #12601), v2.38.0 (#12997), v2.40.3 (#13311), v5.7.1 (#14462, #14490), v5.8.1 (2026-11-27) |
| trust | https://docs.docker.com/compose/trust-model/ |
| svc-doc | https://docs.docker.com/reference/compose-file/services/#pre_start (Compose 5.3.0 and later) |
| order-doc | https://docs.docker.com/compose/how-tos/startup-order/ |
| restart-doc | https://docs.docker.com/engine/containers/start-containers-automatically/ |
| subpath | https://docs.docker.com/engine/storage/volumes/#mount-a-volume-subdirectory; Engine 26.0 release notes, https://docs.docker.com/engine/release-notes/26.0/ |
| compose-10596 | https://github.com/docker/compose/issues/10596, open: `up --wait` ends with 1 beside a one-shot container |
| systemd | https://www.freedesktop.org/software/systemd/man/latest/systemd.socket.html (sockets before `sockets.target`); Docker's unit, https://github.com/moby/moby/blob/master/contrib/init/systemd/docker.service (default dependencies). That `basic.target` follows `sockets.target` is known, not looked up |
| moby-start | https://github.com/moby/moby/blob/docker-v29.10.2/daemon/start.go (`containerStart`) |
| moby-monitor | https://github.com/moby/moby/blob/docker-v29.10.2/daemon/monitor.go (`handleContainerExit`, `errSetupNetworking`) |
| moby-daemon | https://github.com/moby/moby/blob/docker-v29.10.2/daemon/daemon.go (`HasBeenStartedBefore`) |
| compose-exec | https://github.com/docker/compose at v5.8.1: `pkg/compose/executor.go` (`runPhase`, `phaseCancel`), `pkg/compose/reconcile.go` (`startPhaseDependencies`, `planStopDependents`) |
| sudoers | https://www.sudo.ws/docs/man/sudoers.man/ (`always_set_home`) |
| images | the manifests of `ghcr.io/ssvenb/claude-sandbox-{services,runs,drivers,web-server}:main` |
| #573 | https://github.com/ssvenb/claude-sandbox/pull/573 at `240b21d4`, `research/existing-projects/` (a draft, not merged) |
| os-compose | https://github.com/ai-openshell/openshell/tree/v0.1.15/deploy/docker (`docker-compose.yml`, `gateway.toml`) |
| os-010 | https://github.com/ai-openshell/openshell/blob/v0.1.15/docs/upgrade/0-1-0.mdx |
| os-0115 | https://github.com/ai-openshell/openshell/releases/tag/v0.1.15 (2026-12-30) |
| os-drivers | https://github.com/ai-openshell/openshell/blob/v0.1.15/docs/extensibility/drivers.mdx |
| PoC | [lab/040](../../lab/040-stack-from-compose/README.md) to [lab/049](../../lab/049-wait-one-shot/README.md) and [lab/level2](../../lab/level2/README.md), pull request #583; the product's images and code at `3fe72bbc` |

## Docker Compose, as a dependency

It is one already (INST-08). Apache-2.0; v5.8.1 of 2026-11-27, last commit 2026-12-18; a release or more each month. Engine 28.0, which we ask for, has volume subpaths (26.0).

## Contradictions between sources

- Bind mounts in a published file: the documentation says no, the release notes and our try say yes.
- `up --wait` beside a one-shot container: an open issue says status 1, [E2](experiments/volumes-and-boot.md#e2) gave 0. **Settled:** the PoC got 0 from 5.7.0 to 5.8.1, whether or not another container depends on it ([lab/049](../../lab/049-wait-one-shot/README.md)).
- Docker advises against restart policies together with a process manager ([restart-doc]). Today's stack has both, the unit and `unless-stopped`; without the unit it follows the advice.
