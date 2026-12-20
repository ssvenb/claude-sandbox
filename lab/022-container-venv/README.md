---
tests: [ASM-22]
verdict: confirmed
---

# 022: a container-only venv against a `.venv` shared in the checkout

## Assumption

> A venv at a container-only `UV_PROJECT_ENVIRONMENT` lets the host and the container use the same mounted checkout without breaking each other, which a `.venv` in the checkout shared by both does not.

## Source

[research/docker-stack/findings/06-host-programs.md](../../research/docker-stack/findings/06-host-programs.md), row ASM-22 of [research/assumptions.md](../../research/assumptions.md).

## Hypothesis

With a checkout mounted at its own path in a container as the user's uid: (1) the host's `.venv`
does not run in the container, and the container's `uv run` rewrites it so that it no longer runs
on the host; (2) with `UV_PROJECT_ENVIRONMENT` at a path only the container has, the container's
`uv sync`/`uv run` work and the host's `.venv` is byte-for-byte unchanged and still runs. It fails
if the shared `.venv` works from both sides, or if the container-only venv still touches the
checkout's `.venv`.

## Criteria

- **Confirmed**: the shared `.venv` breaks one side in a realistic setup, and the container-only
  venv leaves the host's `.venv` unchanged (same fingerprint of names, sizes and mtimes) and working.
- **Refuted**: the shared `.venv` works from both sides without harm in every setup tried, or the
  container-only venv changes or breaks the host's.

## Timebox

45 minutes. Used: about 20.

## Setup and versions

- Commit 5bfd281b. Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136. This sandbox is a
  container in a user namespace (uid 0 → 100000, 65536 ids) with its own dockerd; user `node`, uid
  999, gid 1000. "The host" is this sandbox: `/usr/bin/python3` 3.13.5, uv 0.14.0.
- A clone of the repository at `/tmp/lab022/checkout`, mounted at the same path. The real
  checkout's `.venv` is never touched.
- Container `py312`: `python:3.12-slim@sha256:d3483490…0c14` (Python 3.12.16 at `/usr/local/bin`)
  with uv 0.14.0 (`ghcr.io/astral-sh/uv:0.14.0@sha256:63f07325…2c7f`).
- Container `samepy`: `debian:trixie-slim@sha256:353279db…3747` with Debian's `python3` 3.13.5 at
  `/usr/bin/python3`: the host's very interpreter path and version (lab/021's image has the same).
- Containers run `--user 999:1000 --cap-drop ALL --userns host`.

## How to run

`./run.sh` (needs docker and network access to PyPI). Output: `results/run.log`.

## Results

```text
host: /usr/bin/python3 Python 3.13.5, uv 0.14.0; container: /usr/local/bin/python3 Python 3.12.16
== 1. the host makes the checkout's .venv (uv sync --frozen, its default groups)
   home=/usr/bin version=3.13.5 python->/usr/bin/python3
   host .venv ok: /tmp/lab022/checkout/.venv/bin/python 3.13.5 pytest 9.2.0
== 2. the container runs the shared .venv's python as it is
   docker: … exec: "/tmp/lab022/checkout/.venv/bin/python": stat …: no such file or directory
== 3. the container runs 'uv run' (its own python) on the shared .venv
   Installed 38 packages in 264ms
   container uv run ok: /tmp/lab022/checkout/.venv/bin/python 3.12.16
   .venv now: home=/usr/local/bin version=3.12.16 python->/usr/local/bin/python3
   the host after it: ./run.sh: 13: .venv/bin/python: not found
== 4. the host makes its .venv again; the container uses UV_PROJECT_ENVIRONMENT=/tmp/cvenv, a path only it has
   host .venv fingerprint before: 0fe165608e03c1ad (home=/usr/bin version=3.13.5 python->/usr/bin/python3)
   container uv run ok: /tmp/cvenv/bin/python 3.12.16 fastapi 0.165.0
   host .venv fingerprint after:  0fe165608e03c1ad (home=/usr/bin version=3.13.5 python->/usr/bin/python3)
   the host after it: host .venv ok: … 3.13.5 pytest 9.2.0
   git status of the checkout: (empty = clean)
== 5. a container whose python is the host's very path and version (/usr/bin/python3 Python 3.13.5) on the shared .venv
   shared .venv as it is: ok 3.13.5
   the container syncs it as the service's runtime would (uv sync --frozen --no-dev):
    - pytest-xdist==3.9.0
    - ruff==0.17.7
   the host after it: ModuleNotFoundError: No module named 'pytest'
```

**Observations**

- The `.venv`'s `bin/python` is a symlink to the interpreter that made it (`/usr/bin/python3`); in a
  container without that path it dangles and nothing in the venv starts (2).
- The container's `uv run` silently recreates the shared `.venv` for its own interpreter (3.12 at
  `/usr/local/bin`), after which the host's `.venv` does not start (3).
- With `UV_PROJECT_ENVIRONMENT` at a container-only path, the container's sync and run work and the
  host's `.venv` keeps the same fingerprint and still runs; the checkout stays clean (4).
- Even when both sides have the same interpreter path and version, the shared `.venv` runs from both
  (5), but a sync with other groups (the runtime's `--no-dev` against the host's default dev
  group) removes the host's packages.

## Verdict

**confirmed**: the container-only venv keeps both sides working; the shared `.venv` breaks the host
when the interpreters differ (the common case) and when the two sides sync different groups, even
with identical interpreters.

## Limits

- One host interpreter (this sandbox's Debian 3.13.5) and two container interpreters. A host whose
  `.venv` points into uv-managed Pythons under `~/.local/share/uv/python` (inside the mounted
  `$HOME`) was not tried; there the symlink would resolve in the container too, but glibc and the
  groups question remain.
- The container-only venv sat at `/tmp/cvenv` inside the container (gone with it); the image of
  [021](../021-host-image/README.md) puts it at `/opt/venv` in the image, which behaves the same for
  the checkout.

## Implications for A′

Keep the services' venv out of the checkout (`UV_PROJECT_ENVIRONMENT=/opt/venv` in the image), as
phase 1(c) of the migration says, and make sure nothing in the container runs `uv` without it (a
`uv run` without the variable rewrites the host's `.venv`). After the migration the host needs no
`.venv` at all, but during phases 1–3, and for developers running tests on the host, both exist.
