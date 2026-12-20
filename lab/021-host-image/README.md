---
tests: [ASM-21]
verdict: confirmed
---

# 021: one host image holds every program the services need

## Assumption

> One image can hold every program the services need: Python matching `pyproject.toml`, uv with the locked environment, git, jq, openssl, openssh-client, openconnect, hostname, ca-certificates, a pinned and checksummed oauth2-proxy, Node 20.19+ with the `claude` CLI, and the web UI's build. Each one starts as the user's uid with `--cap-drop ALL`.

## Source

[research/docker-stack/findings/06-host-programs.md](../../research/docker-stack/findings/06-host-programs.md), row ASM-21 of [research/assumptions.md](../../research/assumptions.md).

## Hypothesis

A `Dockerfile` on a digest-pinned Debian trixie base builds with all of them (oauth2-proxy and Node
checked against their published SHA-256), and each program's version command exits 0 in a container
run as `--user 999:1000 --cap-drop ALL --security-opt no-new-privileges --userns host`. It fails if
a program cannot be installed, the build fails, or any program does not start under those flags.

## Criteria

- **Confirmed**: the build succeeds and every listed program answers (exit 0) under the flags, with
  `CapEff` 0 and uid 999.
- **Refuted**: some listed program cannot be put in the image, or cannot start as the uid without
  capabilities, with no fix inside the image.

## Timebox

1 hour. Used: about 20 minutes.

## Setup and versions

- Commit 5bfd281b. Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136. This sandbox is itself a
  container in a user namespace (uid 0 → 100000, 65536 ids) with its own dockerd; user `node`, uid 999,
  gid 1000.
- Base `debian:trixie-slim@sha256:353279db…3747`; uv from `ghcr.io/astral-sh/uv:0.14.0@sha256:63f07325…2c7f`.
- oauth2-proxy v7.15.6 (released 2026-11-05), sha256 `91b3e86d…1f0` from the release's own
  `oauth2-proxy-v7.15.6.linux-amd64.tar.gz-sha256sum.txt`
  (https://github.com/oauth2-proxy/oauth2-proxy/releases/tag/v7.15.6, accessed 2026-12-20).
- Node v22.24.0, sha256 `041b90ba…a463` from https://nodejs.org/dist/latest-v22.x/SHASUMS256.txt
  (accessed 2026-12-20), checked with `sha256sum -c` as SEC-78 checks the install hook's tarball.
- `@anthropic-ai/claude-code` 2.1.353 (npm, 2026-12-20).
- apt packages (as installed, not pinned by version; see Limits): python3 3.13.5-1, git 2.47.3,
  jq 1.7.1, openssl 3.5.10, openssh-client 10.0p1, openconnect 9.12, hostname 3.25,
  ca-certificates 20250419.
- The locked environment: `uv sync --frozen --no-dev --no-install-project` from the repository's
  `pyproject.toml` and `uv.lock` into `UV_PROJECT_ENVIRONMENT=/opt/venv`.
- The web UI: `npm ci && npm run build` in `web/` (what `drivers/web/setup.sh` runs), from a
  `git archive` of the commit, its `dist/` kept at `/opt/web-dist`.
- The image is per user (`claude-sandbox-host:NAME`): build args write the user's `/etc/passwd`
  and `/etc/group` lines (see [003](../003-passwd-entry/README.md)).

## How to run

`./run.sh` (needs docker and network access). It writes `results/run.log` and `results/build.log`.
The image is tagged `claude-sandbox-host:lab021`; [019](../019-update-in-container/README.md) reuses it.

## Results

`results/run-1-without-passwd-entry.log`, the first build (no passwd entry, `PATH` without `/usr/sbin`):

```text
[255] ssh -V -> No user exists for uid 999
[127] openconnect --version -> sh: 1: openconnect: not found
```

`results/run.log`, after the two fixes (passwd entry by build arg; `/usr/sbin` on `PATH`):

```text
image: claude-sandbox-host:lab021 id=sha256:a507fa81… size=1199359771 bytes
[0] python3 --version -> Python 3.13.5
[0] uv --version -> uv 0.14.0 (x86_64-unknown-linux-musl)
[0] /opt/venv/bin/python -c 'import fastapi,uvicorn,httpx,jwt,requests,websockets,google.auth;…' -> venv imports ok, python 3.13.5
[0] git --version -> git version 2.47.3
[0] jq --version -> jq-1.7
[0] openssl version -> OpenSSL 3.5.10 1 Dec 2026
[0] ssh -V -> OpenSSH_10.0p2 Debian-7+deb13u4, OpenSSL 3.5.10 1 Dec 2026
[0] openconnect --version -> OpenConnect version v9.12-3+deb13u2 …
[0] hostname -> e32f43418a4f
[0] oauth2-proxy --version -> oauth2-proxy v7.15.6 (built with go1.26.10)
[0] node --version -> v22.24.0
[0] npm --version -> 10.9.9
[0] claude --version -> 2.1.353 (Claude Code)
[0] ls /opt/web-dist/index.html -> /opt/web-dist/index.html
[0] … ca-certificates bundle present
[0] … uid 999 euid 999 0000000000000000 = CapEff
```

Layer sizes (`docker history`): the claude CLI 496 MB, apt packages 200 MB, Node 196 MB, the venv
99 MB, base 79 MB, uv 44 MB, oauth2-proxy 43 MB, the web build 32 MB.

**Observations**

- Every program installs and answers as uid 999 with no effective capabilities, under
  `--cap-drop ALL --security-opt no-new-privileges --userns host`.
- Without a passwd entry for uid 999, `ssh` refuses to start ("No user exists for uid 999").
- Debian installs `openconnect` in `/usr/sbin`, which a plain user `PATH` lacks;
  `plugins/vpn/anyconnect.py` finds it with `shutil.which("openconnect", path=env["PATH"])`.
- The image is 1.2 GB, not the 300–500 MB the research estimated; the claude CLI is 40 % of it.

**Inference**

- The passwd entry is not optional: the gcp-vm broker's `ssh` (and anything calling `getpwuid`)
  needs it. A per-user image with build args is the simplest way (003).
- The image's fixed `PATH` must include `/usr/sbin` (or openconnect be linked into `/usr/local/bin`).

## Verdict

**confirmed**, with two requirements on the image the assumption did not name: a passwd entry for
the user's uid, and `/usr/sbin` on `PATH`.

## Limits

- Each program was started with its version command (and the venv by importing its packages), not
  doing its real job (no oauth2-proxy login, no AnyConnect login, no ssh to a VM, no `claude auth`).
- apt packages are pinned by the base image's digest and the day's archive only, not by version or
  snapshot: a rebuild on another day may get other versions.
- amd64 only (the checksums are for linux-amd64 / linux-x64).
- Built with local `docker build`; building it through the broker's `image.build` is ASM-15's.
- The web build sits at `/opt/web-dist`; the server today serves `web/dist` of the checkout
  (`drivers/web/front.py`), so either the server learns that path or the build goes into the
  mounted checkout (as 019 does).

## Implications for A′

The image is feasible as described. Add to the migration's phase 2: the per-user passwd entry,
`/usr/sbin` on the fixed `PATH`, and a size budget of about 1.2 GB (an image update is rarer but
heavier than the research assumed). Pinning apt versions (snapshot.debian.org) is worth deciding if
reproducible image digests matter for the "image changed?" check of the web UI's update.
