---
tests: [ASM-24]
verdict: confirmed
---

# 024: a marker's device and inode tell a same-path mount from one that is not

No wiki experiment ran this; it is the "same-path drift" guard of [migration.md](../../research/docker-stack/migration.md).

## Assumption

> A start-up check that compares a marker file written by install.sh on the host with the same path seen inside the container (device and inode) tells a path mounted at its identical host path from one that is not.

Source: [ASM-24](../../research/assumptions.md), page [migration.md](../../research/docker-stack/migration.md).

## Hypothesis

`write_marker.py` (the install.sh side, on the host) writes `.claude-sandbox-marker` in each root and
records `(st_dev, st_ino)` in a manifest. `check_marker.py` (the supervisor's start-up check, in the
container, as uid 999) passes exactly when every root is mounted at its identical host path (directly,
read-only, or through a parent mounted at its identical path), and fails, naming the root, when it is
not mounted, mounted elsewhere, or shadowed by another directory, a volume or the image carrying a
copy of the marker. It fails if any wrong case passes or a right case fails.

## Criteria

- **Confirmed**: cases 1, 1b, 1c pass; cases 2–6 fail with root A named (MISSING or DIFFERENT).
- **Refuted**: any other outcome.

## Timebox

30 minutes. Used: about 15.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic.
- `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`
  (`deps.txt`); `Dockerfile.baked` (built and removed by run.sh) for case 6. Standard library only.
- Nested sandbox: this sandbox is a container in a user namespace (uid 0 → 100000, 65536 ids) with its
  own dockerd; user `node` uid 999 gid 1000 in the docker group.
- Two roots: A = `/tmp/lab024/home/state` (stands for `$HOME/.local/state/claude-sandbox`), B =
  `$HOME/.lab024-root`. In this sandbox both are on the same overlay filesystem (dev 225).

## How to run

`./run.sh` (output in `results/run.log`).

## Results

Raw: [results/run.log](results/run.log). Summary of the run logged:

| Case | A's result | Check |
|---|---|---|
| 1. both roots at identical paths | SAME | pass |
| 1b. the same `:ro`, with root's unit's flags | SAME | pass |
| 1c. parents (`/tmp/lab024`, `$HOME`) at identical paths | SAME | pass |
| 2. A not mounted | MISSING | FAIL, exit 1 |
| 3. A mounted at `/state` | MISSING | FAIL |
| 4. another host dir with a copy of the marker at A's path | DIFFERENT (same dev 225, other inode) | FAIL |
| 5. a named volume with a copy at A's path | DIFFERENT (dev 2049) | FAIL |
| 6. the marker baked into the image at A's path | DIFFERENT (dev of the overlay) | FAIL |

B stays SAME in every case, so each failure names only the root that is wrong.

**Observations**: as hypothesised. A bind mount shows the host's `st_dev` and `st_ino` inside the
container. A copy at the right path is caught by the inode even on the same device (case 4).

**Inference**: comparing device and inode, not content, is what catches case 4–6; a content or
existence check would pass them. The check needs the manifest from the host side (install.sh writes
it into a mounted directory such as `~/.config/claude-sandbox`), and must be refreshed whenever
install.sh replaces a marker file (a new inode).

## Verdict

**Confirmed.**

## Limits

- Nested sandbox; both roots on one overlay filesystem. On a host where roots sit on different
  filesystems (btrfs subvolumes, NFS, tmpfs `/tmp`) the bind mount still shows the source's
  `st_dev`; not measured here. btrfs reports per-subvolume device numbers, which stay the same
  through a bind mount (kernel behaviour, not tested here).
- It proves the mount is the right directory at start; it does not watch for later re-mounts.
- Not run against the real install.sh or a real supervisor (neither exists in A′ form yet).

## Implications for A′

The supervisor's start-up check from the migration plan works as designed: write one marker per
same-path root (state, data, config, mirrors, checkout, `/tmp`, `/run/claude-sandbox`) at install
time, compare `(st_dev, st_ino)` before starting any program, and refuse to start naming the root.
