**Feasibility:** no assumptions

# Sources

All accessed **2027-01-01**, read and not run. Releases, licences, commits and advisories are GitHub's API on that day. A path without an address lies in the repository and at the tag named in its block's head.

## Kata Containers, 4.5.0 (`9320643b`), https://github.com/kata-containers/kata-containers

| Name | What |
|---|---|
| kata-install | `docs/installation.md`, "Use Kata Containers with Docker": the Rust runtime, `/opt/kata/runtime-rs/bin/containerd-shim-kata-v2` with `configuration-qemu-runtime-rs.toml` |
| kata-two | `docs/migrating-config-go-runtime-to-runtime-rs.md`, "Go runtime deprecation" |
| kata-docker | `docs/how-to/how-to-use-kata-with-docker.md`: the Go runtime, archive `kata-go-static` |
| kata-dind | `docs/how-to/how-to-run-docker-with-kata.md` |
| kata-limits | `docs/Limitations.md` |
| kata-fc | `docs/how-to/how-to-use-kata-containers-with-firecracker.md` |
| kata-conf | `src/runtime/config/configuration-qemu.toml.in`, `src/runtime/Makefile` (`DEFMEMSZ`, `DEFVCPUS`), and for the Rust runtime `src/runtime-rs/config/configuration-qemu-runtime-rs.toml.in`, `src/runtime-rs/Makefile` |
| kata-kernel | `tools/packaging/kernel/configs/fragments/common/*.conf` and `…/x86_64/*.conf`: `CONFIG_TUN`, `CONFIG_OVERLAY_FS`, `CONFIG_NF_NAT` there, no `CONFIG_KVM` or `CONFIG_WIREGUARD` |
| kata-ci | `tests/integration/docker/gha-run.sh`; `.github/workflows/basic-ci-amd64.yaml`, `run-docker-tests`, with `qemu` and `qemu-runtime-rs` among others |
| kata-rel | https://github.com/kata-containers/kata-containers/releases/tag/4.5.0 (`kata-static-4.5.0-amd64.tar.zst`, 1,005 MiB, the one with the Rust runtime) |
| kata-6688, kata-9340, kata-10093, kata-13080, kata-13763, kata-14103, kata-14505, kata-14699 | `https://github.com/kata-containers/kata-containers/issues/<number>`. Repairs: of 9340 pull request 12754 (Go), of 13080 pull request 13082 (both), of 14103 pull request 14128 (Rust) |
| kata-2gv2 | https://github.com/kata-containers/kata-containers/security/advisories/GHSA-2gv2-cffp-j227; the list: https://github.com/kata-containers/kata-containers/security/advisories |

## Other runtimes

| Name | What |
|---|---|
| crun-2090 | https://github.com/containers/crun/issues/2090; also `krun.1.md` of crun 1.32 |
| libkrun | https://github.com/libkrun/libkrun at v2.0.0: `README.md`, `docs/security-model.md` |
| fc-spec | https://github.com/firecracker-microvm/firecracker/blob/v1.19.0/SPECIFICATION.md; also `docs/design.md` |
| cloud-hypervisor | https://github.com/cloud-hypervisor/cloud-hypervisor (releases and advisories only) |
| gvisor-dind | https://github.com/google/gvisor/blob/5b39b1a8/g3doc/user_guide/tutorials/docker-in-gvisor.md |
| gvisor-faq | `g3doc/user_guide/FAQ.md`, "DNS doesn't work on a Docker user defined bridge network"; `g3doc/architecture_guide/platforms.md` |
| sysbox-readme | https://github.com/nestybox/sysbox/blob/v0.7.2/README.md; releases, commits since 2026-10-01 and open issues |
| virtiofsd-203 | https://gitlab.com/virtio-fs/virtiofsd/-/issues/203 |
| smolvm, microsandbox | the READMEs of https://github.com/smol-machines/smolvm and https://github.com/superradcompany/microsandbox, searched for a runtime of Docker's or containerd's |
| docker-reload | https://docs.docker.com/reference/cli/dockerd/#configuration-reload-behavior |
| docker-runtimes | https://docs.docker.com/engine/daemon/alternative-runtimes/ |
| gh-nested | https://docs.github.com/en/actions/concepts/runners/github-hosted-runners |

## Docker Sandboxes

| Name | What |
|---|---|
| sbx-install | https://docs.docker.com/sandboxes-cli/install/, read as `content/manuals/sandboxes-cli/install.md` of https://github.com/docker/docs at `5103ce13` |
| sbx-arch | https://docs.docker.com/sandboxes/architecture/ |
| sbx-497 | https://github.com/docker/sbx-releases/issues/497 and https://github.com/docker/sbx-releases/issues/425 |

The rest is on [alternatives' page](../alternatives/findings/03-foundations.md#docker-sandboxes).

## OpenShell

| Name | What |
|---|---|
| osvm-runtimes | https://github.com/ai-openshell/openshell/blob/v0.1.15/docs/how-it-works/sandboxes/runtimes.mdx, "Select a Compute Driver" and "MicroVM Driver"; read on `main` at `652df472`, the quoted sentences also found at v0.1.15 |
| osvm-readme | https://github.com/ai-openshell/desktop/blob/84ad7a01/crates/openshell-driver-vm/README.md; `src/driver.rs` there, `suspend_sandbox` |
| os-5925, os-6522, os-6524, os-3856 | `https://github.com/ai-openshell/openshell/issues/<number>` |
| os-5932 | https://github.com/ai-openshell/openshell/pull/5932, its reviews and comments up to 2026-12-29; the test of Docker is the comment of 2026-12-28. It belongs with https://github.com/ai-openshell/desktop/pull/103, open |

## Ours

At `60cd60b1`: `install-host.sh`, `src/broker/sandbox_api.py`, `src/broker/stack.py`, `src/broker/spec/`, `src/orchestration/`, `src/services/sandbox/spec/REQUIREMENTS.md`, `plugins/virtualization/`, `plugins/dev-server/`, `plugins/gcp-vm/`, `plugins/vpn/`, `spec/`. At `origin/main`, `a75cc8d0`: `plugins/virtualization/` with the KVM broker of #606.
