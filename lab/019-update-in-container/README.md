---
tests: [ASM-19]
verdict: confirmed
---

# 019: the update's `git pull` and install.sh's in-container part, inside the host-side container

## Assumption

> Inside the host-side container as the user's uid, `git pull --ff-only` in the mounted checkout and install.sh's in-container part (the uv sync into `UV_PROJECT_ENVIRONMENT` and the web UI's build) succeed.

## Source

[research/docker-stack/findings/07-redesign.md](../../research/docker-stack/findings/07-redesign.md) (7.1), row ASM-19 of [research/assumptions.md](../../research/assumptions.md).

## Hypothesis

In the host image of [021](../021-host-image/README.md) run as `--user 999:1000 --cap-drop ALL
--security-opt no-new-privileges --userns host --network host` with `$HOME` mounted at `$HOME`
(the checkout inside it): `git pull --ff-only origin main` fast-forwards and leaves files owned by
999; `uv sync --frozen --no-dev --inexact` (install.sh's environment step, line 144) into
`UV_PROJECT_ENVIRONMENT` exits 0 without making a `.venv` in the checkout; and `npm ci && npm run
build` in `web/` (drivers/web/setup.sh) builds `web/dist` owned by 999. It fails if any of the
three fails.

## Criteria

- **Confirmed**: the pull, the sync and the build all exit 0 as the uid, with files owned by 999.
- **Refuted**: any of them fails under those flags for a reason the container's setup causes.

## Timebox

45 minutes. Used: about 25.

## Setup and versions

- Commit 5bfd281b. Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136. This sandbox is a
  container in a user namespace (uid 0 → 100000, 65536 ids) with its own dockerd; user `node`, uid
  999, gid 1000, `$HOME=/home/node` (mode 700).
- Image `claude-sandbox-host:lab021` from [021](../021-host-image/Dockerfile): Debian trixie,
  Python 3.13.5, uv 0.14.0, git 2.47.3, Node v22.24.0 / npm 10.9.9, the locked env at `/opt/venv`
  (`UV_PROJECT_ENVIRONMENT`, root-owned), a passwd entry for uid 999. run.sh builds it through
  `../021-host-image/run.sh` when it is missing.
- A clone under `$HOME/lab019`: `origin` (a plain repository on branch `main`, moved two commits
  ahead of the checkout) and `checkout` (cloned from it). Nothing is pushed; the real checkout is
  never touched.

## How to run

`./run.sh` (needs docker; network access to npm). Output: `results/run.log`.

## Results

```text
checkout HEAD before: 5bfd281b, origin/main: a7f1b48d
== (a) git pull --ff-only origin main, as 999:1000 (the checkout's owner)
   Updating 5bfd281b..a7f1b48d
   Fast-forward
    LAB019 | 1 +
   HEAD now: a7f1b48d; LAB019 owned by: 999:1000; .git/FETCH_HEAD by: 999:1000
== (b) the same pull as another uid (1234:1234), the alternative expected to fail
   fatal: cannot change to '/home/node/lab019/checkout': Permission denied
== (b2) the same pull as root in the container (capabilities kept, so past the modes): git's ownership check
   fatal: detected dubious ownership in repository at '/home/node/lab019/checkout'
== (c) install.sh's environment step, in the container: uv sync --frozen --no-dev --inexact, UV_PROJECT_ENVIRONMENT=/opt/venv (the image's venv)
   Checked 28 packages in 3ms
   exit 0
   the checkout has a .venv afterwards: no
== (c2) a sync that must install something (the dev group, as a uv.lock change would) into the image's root-owned venv
     cause: failed to create directory `/opt/venv/lib/python3.13/site-packages/iniconfig-2.3.1.dist-info`: Permission denied (os error 13)
   exit 2
== (c3) the same, into a venv the user owns (UV_PROJECT_ENVIRONMENT=/home/node/lab019/venv, under the mounted $HOME)
   exit 0
   venv ok
== (d) the web UI's build in the mounted checkout (setup.sh: cd web && npm ci && npm run build)
   exit 0
   ✓ built in 1.97s
   web/dist/index.html owned by: 999:1000
== (e) the whole install.sh --yes --no-launchers in the container, as it is today (what is not the container's)
   ⚠️  install.sh: docker is missing: sandboxes are containers.
   ❌ install.sh: Missing: docker. Have them installed as root, then run ./install.sh again:
   exit 1
```

**Observations**

- (a) The pull fast-forwards as the uid, with no `safe.directory` exception: the files belong to the
  same uid inside and out. New files and `.git` files are owned by 999:1000.
- (b, b2) Another uid cannot even enter `$HOME` (mode 700); root with its capabilities gets past the
  modes and is stopped by git's "dubious ownership" check.
- (c) The sync against the image's venv exits 0 and makes no `.venv` in the checkout, but only
  because nothing needs installing. (c2) Where something does (here the dev group; equally a
  `uv.lock` that changed), it fails: `/opt/venv` is root's. (c3) A venv the user owns syncs.
- (d) The web build succeeds in the mounted checkout; `web/dist` is owned by 999.
- (e) install.sh as it is today stops at its host checks (docker missing), before any step.

**Inference**

- The update path works if `uv.lock` did not change; when it did, the image's venv is stale and
  either the image is rebuilt (the research's position: a lock change is an image change, which
  ends sessions) or the venv must be the user's (chowned at build, since the image is per user, or
  kept under `$HOME` at a container-only path such as `~/.local/state/claude-sandbox/venv`).
- install.sh needs the split the research describes (7.5): an in-container entry point that runs
  only the sync and the drivers' hooks, without the host checks.

## Verdict

**confirmed**: pull, sync and web build succeed as the uid. With the limit that the sync into a
root-owned image venv succeeds only as a no-op.

## Limits

- The origin is a local repository; a pull over HTTPS or SSH from GitHub (credentials from the
  mounted `~/.gitconfig`, `~/.ssh`, and the image's ca-certificates) was not tried.
- install.sh's in-container part was run as its two commands, not as a split install.sh (which
  does not exist yet); the drivers' other hooks were not run.
- The web build went into the mounted checkout, not into the image.

## Implications for A′

- Phase 5's update works as planned for code-only updates.
- Decide where the venv lives: root-owned in the image (a `uv.lock` change then needs an image
  rebuild and ends sessions; the web UI must tell the two apart) or user-owned (chown at build, or
  under `$HOME`), which lets the update sync dependencies without re-creating the container. The
  latter keeps more updates session-preserving (WEB-36).
- install.sh needs an in-container mode that skips the host checks.
