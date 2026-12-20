**Feasibility:** no assumptions

# What the lab verdicts change

The PoC engineer tested ASM-01..ASM-24 under `lab/` on 2026-12-20 (pull request #495; summary in
[lab/README.md](../../lab/README.md), accessed 2026-12-20). All ran in a nested sandbox (Docker
29.10.2 in a user namespace, kernel 6.8.0), not on a real host. Statuses are in
[../assumptions.md](../assumptions.md). This page folds each experiment's Verdict, Limits and
Implications into the wiki; the research itself was not redone.

**Result**: 22 doable, ASM-08 inconclusive, ASM-23 not doable. **The recommendation, A′ with S1,
stands** (confidence medium-high, unchanged): nothing A′ rests on was refuted. ASM-23 was about
option A, and its refutation only corrects why A is rejected (below).

## Facts from the experiments, and where they land

| # | Fact (source) | Change to the wiki | Confidence |
|---|---|---|---|
| 1 | With `--cap-drop ALL` alone a setuid-root binary still reaches euid 0; with `no-new-privileges` alone it keeps capabilities. Only `--user` + `--cap-drop ALL` + `no-new-privileges` together gain nothing ([016](../../lab/016-setuid-capdrop/README.md)) | Root's unit fixes `--user uid:gid --userns host --cap-drop ALL --security-opt no-new-privileges` **unconditionally** ([7.5](findings/07-redesign.md#75-what-installsh-becomes-next-to-install-hostsh)) | high |
| 2 | On a userns-remap daemon, without `--userns host` Docker refuses host networking; with it, the container reaches the broker as the uid and writes files owned by it ([014](../../lab/014-userns-remap-unit/README.md)). `--userns host` is harmless without remap ([017](../../lab/017-reboot-no-login/README.md) uses the same flags) | `--userns host` always in the fixed flags; the unit fails loudly, it cannot degrade silently | high |
| 3 | A socket in a `:ro` bind mount still accepts connections ([016](../../lab/016-setuid-capdrop/README.md)) | Mount `/run/claude-sandbox` **read-only** | high |
| 4 | Image tags are global to the daemon; the `claude-sandbox.owner` label is set by the broker from the builder's uid ([015](../../lab/015-image-build-host/README.md); the cross-user case is **inference, not tested**) | Root's unit checks the image's owner label against the uid, or runs an image id it recorded, never the tag alone (new risk, phase 3) | medium |
| 5 | A passwd entry baked at build (`--build-arg USER_UID/GID/NAME/HOME`) works and needs no writable `/etc/passwd`; a uid change then needs a rebuild ([003](../../lab/003-passwd-entry/README.md), [021](../../lab/021-host-image/README.md)) | Write the entry when the per-user image is built (phase 2), not at start | high |
| 6 | A path renamed inside the container that also exists on the host is accepted by the broker and mounted **from the host**, silently ([004](../../lab/004-broker-same-path/README.md) case d) | The same-path drift check is **required**, not optional. A marker's `(st_dev, st_ino)` per root tells a real same-path mount from a missing or different one ([024](../../lab/024-same-path-marker/README.md)) | high |
| 7 | 15 of 16 swept mount sources accepted; a checkout outside `$HOME` refused (as today). No real session ran ([008](../../lab/008-session-mount-sources/README.md)) | A checkout outside `$HOME` must be mounted at its own path too, or is unsupported: new decision **D10**. A real session on a real host must still log every `sandbox.create` source (008's README gives the commands) | medium |
| 8 | systemd boots as **root with Docker's default capabilities** (no CAP_SYS_ADMIN) given a writable cgroup tree (`-v /sys/fs/cgroup:rw --cgroupns host`); never under `--user` ([023](../../lab/023-systemd-pid1/README.md)) | [options.md](options.md) and [findings/01](findings/01-systemd.md) say "root and a writable cgroup", not "CAP_SYS_ADMIN" | high |
| 9 | The real web server's update, with a supervisor branch added to a copy of `sync()`, restarts every program and itself last; session and job survive ([018](../../lab/018-update-via-supervisor/README.md)). Today `drivers/web/domain/system.py`'s `sync()` restarts nothing outside systemd | Phase 5 must add that branch (no `INVOCATION_ID`, no `systemctl`); its 2–3 days hold | high |
| 10 | `uv sync` into a root-owned venv in the image succeeds only when there is nothing to install ([019](../../lab/019-update-in-container/README.md)); a container-only `UV_PROJECT_ENVIRONMENT` keeps the shared checkout working, a shared `.venv` breaks the host ([022](../../lab/022-container-venv/README.md)) | A changed `uv.lock` needs a venv the user owns, or an image rebuild, which ends sessions: new decision **D9**. Nothing in the container may run `uv` without the variable | high |
| 11 | The image is about **1.2 GB**, needs `/usr/sbin` on `PATH`; apt packages are pinned only by base digest and day; amd64 only; the web build in the image (`/opt/web-dist`) is not where the server looks (`web/dist`) ([021](../../lab/021-host-image/README.md)) | Size budget ~1.2 GB; fixed `PATH` includes `/usr/sbin`; new decision **D11** (pin apt versions?); build the web pages into the checkout, or teach the server the path | high |
| 12 | install.sh needs an in-container mode that skips the host checks ([019](../../lab/019-update-in-container/README.md)); a thin `run.sh` must drop its venv check and the daemon must build argv ([020](../../lab/020-thin-cli/README.md)) | Phases 4 and 5, as planned | high |

## What a real host must still check

The verdicts came from stand-ins. These are **not** shown, and a person should run them once on a
real host before phase 3 ships (commands in each README):

- **ASM-14** ([014](../../lab/014-userns-remap-unit/README.md)): the remapping daemon was
  docker-in-docker. On a real userns-remap host: the unit's container is `UsernsMode=host` and
  writes files owned by the uid; and **agent containers** the broker creates there (remapped,
  reading the user's same-path files as "other") were never started. That is a question of today's
  design too.
- **ASM-17** ([017](../../lab/017-reboot-no-login/README.md)): a userspace boot of systemd in a
  privileged container, not a hardware reboot; the broker was not socket-activated. A real reboot
  with lingering disabled and the user not logged in must show the unit running.
- **ASM-08**: one real session with the plugins that mount most (above).
- **ASM-15**: the two-user tag case (#4 above).
- Everything else ran in a nested user namespace; the kernel paths are the same on a host
  (inference, per each README's Limits).

## Option A′ over A: does it still stand?

**Yes.** The research said A needs root with CAP_SYS_ADMIN; [023](../../lab/023-systemd-pid1/README.md)
shows CAP_SYS_ADMIN is not needed, but **root PID 1 and a writable cgroup tree** (the host's whole
tree in the lab) are. A′ runs as the user's uid with no capabilities, under which systemd cannot run
at all. A's grant is still far larger and is the root-equivalent piece SEC-17 keeps out, while its
gain stays small (the units would be re-registered inside anyway). **Inference**, confidence high.
A delegated sub-cgroup (Podman's way) was not tried and might shrink A's grant; it would still need
a root PID 1.

## Contradictions

- Research vs lab: image size (300–500 MB vs ~1.2 GB) and CAP_SYS_ADMIN (needed vs not): the lab
  measured, so the pages now follow it.
- ASM-03 as worded ("written at start") and 003's recommendation (written at build) do not
  contradict: both work; build time is preferred.
