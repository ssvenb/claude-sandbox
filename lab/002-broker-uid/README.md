---
tests: [ASM-02]
verdict: confirmed
---

# 002: the real broker serves a host-side container run as the user, and not one run as root

## Assumption

> The real broker serves `sandbox.create` and `sandbox.start` to a container run as the user's uid:gid with `/run/claude-sandbox/` bind-mounted, and closes the connection of a container run as root.

## Source

[ASM-02](../../research/assumptions.md), page
[docker-stack/findings/03-uid-broker.md](../../research/docker-stack/findings/03-uid-broker.md). It
rebuilds the wiki's [E2](../../research/docker-stack/experiments/e2-broker-paths.md) (a), (f) and (g),
with the broker run **as root with real binding** instead of as the user with `--no-bind`.

## Hypothesis

A container run with `--user 999:1000 --userns host` and the broker's socket directory bind-mounted
at its own path gets `sandbox.create` and `sandbox.start` served, exactly as a host process of uid
999 does. A container run as uid 0 reaches the socket (Docker's default capabilities include
CAP_DAC_OVERRIDE) and is then closed by the broker's SO_PEERCRED check without any answer. It fails
if the uid-999 container is refused, or if the root container gets an answer.

## Criteria

- **Confirmed**: (a) create and start both answer, and the agent container runs; (b) root gets no
  frame, only a closed connection.
- **Refuted**: (a) is refused or gets no answer, or (b) is answered.

## Timebox

1 hour. Used: about 20 minutes.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2, cgroupfs driver), kernel 6.8.0-136-generic, on 2026-12-20.
- Image `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`
  (Python 3.12.16), for the host-side container, the agent containers (retagged
  `claude-sandbox-lab002:latest` so that the broker takes it) and the root helper.
- The system under test: the repository's `src/broker/broker.py` and `sandbox_api.py` at commit
  `5bfd281b`, copied at run time into a root-owned `/usr/local/lib/claude-sandbox-lab002/` (0755,
  files 0644) and run as root with `python3 -I broker.py --user node`, as `install-host.sh` installs
  it; its socket `/run/claude-sandbox-lab002/broker.sock` (mode 0600, owned by `node`, in a 0755
  directory: the socket unit's `SocketMode=0600`, `SocketUser=`, `DirectoryMode=0755`) and its stage
  directory `/run/claude-sandbox-broker-lab002`. **Real binding** (no `--no-bind`): what Docker is
  handed for each mount is the broker's staged bind of the file it opened. The wiki's E2 ran the
  broker as the user with `--no-bind`. The one difference from the installed broker: it makes its own
  socket instead of systemd's socket activation (no systemd here). Both paths of `listener()` give
  the same mode and owner.
- **The environment is a nested sandbox.** This machine is itself a container in a user namespace
  (uid 0 → 100000, 65536 ids), with its own dockerd. "Root" here is that namespace's root, reached
  through a privileged container that enters PID 1's namespaces (`nsenter -t 1 -m -u -n -i -p`).
  The user `node` (uid 999, gid 1000) is in this sandbox's `docker` group, which is how it can get
  root here. The host-side containers it starts have **no** Docker socket and are not in that group.
- The host-side container takes S1's fixed flags ([04-who-starts.md](../../research/docker-stack/findings/04-who-starts.md)):
  `--user 999:1000 --userns host --network host --init --cap-drop ALL --security-opt no-new-privileges`,
  with `$HOME` and the broker's socket directory mounted at their identical paths.
- Dependencies: [requirements.txt](requirements.txt) (standard library only; Docker and the image).

## How to run

```sh
./run.sh        # writes results/run.log
```

## Results

Raw log: [results/run.log](results/run.log). Excerpt:

```text
(a) host-side container --user 999:1000 --userns host --cap-drop ALL --security-opt no-new-privileges
uid=999 gid=1000 groups=1000
    ls: cannot access '/var/run/docker.sock': No such file or directory
    sandbox.create [uid=999 gid=1000] -> {"result": {"id": "8cb0216c…"}}
    sandbox.start [uid=999 gid=1000] -> {"out": "written-in-the-host-side-container\n"}
    sandbox.start [uid=999 gid=1000] -> {"exit": 0}
    /run/claude-sandbox-broker-lab002/d75882d47cda13f6/1 -> /run/x; label claude-sandbox.owner=999
(b) the same container as root (uid 0, Docker's default capabilities: CAP_DAC_OVERRIDE passes the socket's 0600)
    host.info [uid=0 gid=0] -> ConnectionResetError: [Errno 104] Connection reset by peer
    host.info [uid=0 gid=0] -> the broker closed the connection with no answer
(c) as root with --cap-drop ALL (no DAC override)
    host.info [uid=0 gid=0] -> connect failed: PermissionError: [Errno 13] Permission denied
(d) as another uid, 1234:1234
    host.info [uid=1234 gid=1234] -> connect failed: PermissionError: [Errno 13] Permission denied
(e) the user's uid with another gid, 999:1234 (the broker checks the uid alone)
    host.info [uid=999 gid=1234] -> {"result": {…"version": "29.10.2"}}
```

**Observations**

- The broker ran as root (`ps`: `root … broker.py --user node`), its socket `srw------- node`.
- (a) The uid-999 host-side container, without any Docker socket, got the agent container created
  and started. The agent container read the file the host-side container had written. Docker was
  handed the broker's staged bind (`/run/claude-sandbox-broker-lab002/…/1`), not the path, so the real
  binding path ran. The container carries `claude-sandbox.owner=999`.
- (b) Root in a container passed the socket's mode and was closed with no frame (connection reset),
  for `host.info` and `sandbox.list` alike.
- (c), (d) Root without capabilities, and another uid, were stopped by the socket's 0600 mode
  (EACCES) before the broker saw them.
- (e) The gid plays no part. Only the uid is checked.

**Inference**: the two layers the wiki describes (the file mode, then SO_PEERCRED) hold for a
containerised client exactly as for a host process. The kernel reports the container's uid
unchanged, because `--userns host` keeps it in the host's user namespace.

## Verdict

**Confirmed.**

## Limits

- "Root" and "host" are those of a nested sandbox in a user namespace (see Setup). The kernel's
  SO_PEERCRED translation and the socket's DAC check are the same code on a real host. The uid values
  differ only by the sandbox's offset, which the sandbox's own processes never see.
- The broker made its own socket. On a real host systemd's socket unit makes it (same mode and
  owner, `LISTEN_FDS` path of `listener()`).
- Only `--userns host` on a daemon **without** userns-remap was run. With remap, see ASM-14.

## Implications for A′

The host-side container reaches the broker as the user with no change to layer 1, provided root's
unit fixes `--user <uid>:<gid>` (any gid works). Running it as root would lock it out of the broker
(and that is a guard, not a fault). No Docker socket or docker group is needed in the container.
