---
tests: [ASM-01]
verdict: confirmed
---

# 001: SO_PEERCRED from a container run as the user's uid

Rebuilds the wiki's [E1](../../research/docker-stack/experiments/e1-peercred.md) under `lab/`, adding
the A′ flags (`--userns host --network host --init --cap-drop ALL --security-opt no-new-privileges`).

## Assumption

> A process in a container run with `--user <uid>:<gid>` in the host's user namespace, connecting to a host unix socket bind-mounted into it, is reported by SO_PEERCRED with that uid and gid, as a host process of that uid is.

Source: [ASM-01](../../research/assumptions.md), page
[findings/03-uid-broker.md](../../research/docker-stack/findings/03-uid-broker.md).

## Hypothesis

A server on the host reading `SO_PEERCRED` (as the broker's `peer_uid()` does) sees the same uid
and gid for a container client run `--user 999:1000` (with and without the A′ flags) as for a host
process of uid 999. It fails if the uid or gid differs.

## Criteria

- **Confirmed**: every container client run `--user 999:1000` (no userns, `--userns host`,
  `--pid host`, A′ flags) is reported as uid 999 gid 1000, the same as the host process.
- **Refuted**: any such client is reported with another uid or gid, or cannot connect where the
  host process can.

Controls (expected to lose): `--user 1234`, root in the container, and a user namespace whose uid
0 maps to 50000 (what userns-remap, rootless Docker and Sysbox do).

## Timebox

30 minutes. Used: about 10.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic.
- Image `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`;
  host Python 3.13.5. Standard library only (`deps.txt`).
- **Nested sandbox**: "the host" is this sandbox, itself a container in a user namespace (uid 0 →
  100000, 65536 ids) with its own dockerd. The user is `node`, uid 999 gid 1000, in the docker group.
- `peercred_server.py` (host, as uid 999) listens on `/tmp/lab001-<mode>/s.sock`, mode 600 then
  666; each client sends who it thinks it is; the server prints what SO_PEERCRED says.

## How to run

`./run.sh` (output in `results/run.log`). About 45 s: the server waits 20 s for clients after the last.

## Results

Raw: [results/run.log](results/run.log). Excerpt (mode 600, the broker's mode):

```text
  [host process: my pid=1754 uid=999 gid=1000] -> SO_PEERCRED pid=1754 uid=999 gid=1000
  [container --user 999:1000: my pid=1 uid=999 gid=1000] -> SO_PEERCRED pid=1815 uid=999 gid=1000
  [container --user 999:1000 --userns host: my pid=1 uid=999 gid=1000] -> SO_PEERCRED pid=2036 uid=999 gid=1000
  [container --user 999:1000, A' flags (host net, init, cap-drop ALL, nnp): my pid=55 uid=999 gid=1000] -> SO_PEERCRED pid=2556 uid=999 gid=1000
  client (container --user 1234) uid=1234: connect failed: [Errno 13] Permission denied
  [container as root: my pid=1 uid=0 gid=0] -> SO_PEERCRED pid=2869 uid=0 gid=0
```

Mode 666: `--user 1234` → uid 1234; the user namespace client → **uid 50000** gid 50000.

**Observations**

- Every `--user 999:1000` client, with or without the A′ flags, is reported uid 999 gid 1000, as the
  host process is.
- The pid is translated to the reader's PID namespace (pid 1 inside → 1815 outside); with `--pid host`
  both agree.
- Root in a container passes mode 600 (DAC override) and is reported uid 0; a remapped root is
  reported 50000; uid 1234 cannot connect at mode 600.

**Inference**: the broker's uid check (`uid in self.uids`) treats the A′ container exactly as a host
process of the user, and still rejects root-in-container and remapped uids.

## Verdict

**Confirmed.**

## Limits

- Nested sandbox: both sides are in the same (non-initial) user namespace. On a real host the
  translation is the same kernel code (user_namespaces(7)), but it was not run there.
- A test server, not the real broker (that is ASM-02's experiment).

## Implications for A′

The host-side container, run `--user <uid>:<gid>` without a user namespace of its own, is seen by
the broker as the user. Root's unit must pin `--user` and `--userns host`: root-in-container (uid 0)
and remapped namespaces (uid 50000 here) are seen as other users.
