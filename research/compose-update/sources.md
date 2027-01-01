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
| PoC 2 | [lab/075](../../lab/075-main-tag/README.md), [lab/076](../../lab/076-web-server-last/README.md), pull request #589 |
| gh-token | https://docs.github.com/en/actions/concepts/security/github_token (what is done with `GITHUB_TOKEN` starts no further run, with named exceptions) |
| gh-releases | https://docs.github.com/en/rest/releases/releases ("latest" by `created_at`, the commit's date; `make_latest`; the permission for a commit with other workflow files) |
| gh-create | https://cli.github.com/manual/gh_release_create, read as `gh release create --help` of 2.108.0 (a draft, the files, then published; `--target`, `--latest`) |
| gh-concurrency | https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency (by default one job runs and one waits in a group; a newer one takes the place of the one that waits) |
| pull-policy | https://github.com/compose-spec/compose-spec/blob/main/05-services.md#pull_policy (`always`, `never`, `missing`, and others by age) |
| gh-latest | https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases |
| gh-immutable | https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases |
| gh-billing | https://docs.github.com/en/billing/concepts/product-billing/github-packages (container storage free at present, a month's notice before a change) |
| ghcr-immutable | https://github.com/orgs/community/discussions/181783 (asked 2025-12-12, open); https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry names no such setting |
| bx-create | https://github.com/docker/buildx/blob/master/docs/reference/buildx_imagetools_create.md (`--prefer-index`) |
| compose-hash | https://github.com/docker/compose at v5.8.1: `internal/confighash/hash.go` (`image` is among the hashed keys, `pull_policy` and `depends_on` are not), `pkg/compose/reconcile.go` |
| CI's logs | the runs of `tests.yml` on `main` since 2026-12-28 23:00: numbers 2598, 2602, 2627, 2629, 2636, 2681, 2771, 2773 |

## Docker Compose, as a dependency

It is one already (INST-08). Apache-2.0; v5.8.1 of 2026-11-27, last commit 2026-12-18; a release or more each month. Engine 28.0, which we ask for, has volume subpaths (26.0).

## Contradictions between sources

- Bind mounts in a published file: the documentation says no, the release notes and our try say yes.
- `up --wait` beside a one-shot container: an open issue says status 1, [E2](experiments/volumes-and-boot.md#e2) gave 0. **Settled:** the PoC got 0 from 5.7.0 to 5.8.1, whether or not another container depends on it ([lab/049](../../lab/049-wait-one-shot/README.md)).
- Docker advises against restart policies together with a process manager ([restart-doc]). Today's stack has both, the unit and `unless-stopped`; without the unit it follows the advice.
- **What a new tag does to a container whose image is the same.** [lab/075](../../lab/075-main-tag/README.md) (a) and [044](../../lab/044-update-keeps-session/README.md) had only the changed image's containers made anew, [F2](experiments/fixed-tags.md#f2) all. No contradiction: there the image's name stayed, or changed for that image alone.
- Today's rule that a failed weekly build of one image holds no archive back (CI-48, CI-56) does not go with one tag for all four images: then there is no release.
- **What restarting does.** The user's third part "can be installed just by restarting the docker stack"; [lab/075](../../lab/075-main-tag/README.md) (c) and [F8](experiments/fixed-tags.md#f8) show that no restart fetches or exchanges an image. `up -d` does.
- **"Interface directories"** and `src/interfaces/`: the name is there, but most of it is code inside the containers, and what the host shares lies elsewhere ([10](findings/10-interfaces.md)).
- **Our estimate against the count:** −215 lines, of it −45 in CI, against about −145 and −10 to −15 by [the PoC's patch and prototype](../../lab/level2/README.md#balance-of-the-decided-form). The count holds ([09](findings/09-version-on-host.md#balance)).
- **The migration's order:** this wiki had the unit go after the stack is up, [lab/068](../../lab/068-migration-order/README.md) has it go before `install-host.sh`. The lab's holds; it was run.
- **What STK-09's test does.** `src/broker/README.md` says that a change of the template counts its version up; the tests ask only that it be past fixed numbers, and `fc560300` changed the broker without either.
