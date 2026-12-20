---
tests: [ASM-05]
verdict: confirmed
---

# 005: a socket served in the host-side container is reached from an agent container

## Assumption

> A unix socket that a process in the host-side container listens on, under a same-path mount, is reachable from an agent container that the broker mounts it into.

## Source

[ASM-05](../../research/assumptions.md), page
[docker-stack/findings/02-same-paths.md](../../research/docker-stack/findings/02-same-paths.md). It
rebuilds the wiki's [E2](../../research/docker-stack/experiments/e2-broker-paths.md) (d) with the
broker as root and real binding. It adds the socket file itself as the source, and an agent
container that runs as the user's uid.

## Hypothesis

A socket that a process in the host-side container binds in a 0700 directory with mode 0600, under
`$HOME/.local/state/…` (the shape of the sandbox service's `pass_socket` directory,
`runs/<run>/sockets/<n>`), mounted by the broker read-only into an agent container, accepts that
container's connection, and the two exchange data. It fails if the connect is refused or never
answered.

## Criteria

- **Confirmed**: the agent container gets the server's answer, through a mount of the directory and
  through a mount of the socket file.
- **Refuted**: create refused, or connect fails (ECONNREFUSED, ENOENT, EACCES for the user's uid).

## Timebox

1 hour. Used: about 15 minutes.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2, cgroupfs driver), kernel 6.8.0-136-generic, on 2026-12-20.
- Image `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`
  (Python 3.12.16), for the host-side container, the agent containers (retagged
  `claude-sandbox-lab005:latest` so that the broker takes it) and the root helper.
- The system under test: the repository's `src/broker/broker.py` and `sandbox_api.py` at commit
  `5bfd281b`, copied at run time into a root-owned `/usr/local/lib/claude-sandbox-lab005/` (0755,
  files 0644) and run as root with `python3 -I broker.py --user node`, as `install-host.sh` installs
  it; its socket `/run/claude-sandbox-lab005/broker.sock` (mode 0600, owned by `node`, in a 0755
  directory: the socket unit's `SocketMode=0600`, `SocketUser=`, `DirectoryMode=0755`) and its stage
  directory `/run/claude-sandbox-broker-lab005`. **Real binding** (no `--no-bind`): what Docker is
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
    server in the host-side container: pid=55 uid=999 listening on /home/node/.local/state/lab005/runs/r1/sockets/0/s.sock
    drwx------ 2 999 1000 … /home/node/.local/state/lab005/runs/r1/sockets/0
    srw------- 1 999 1000 … /home/node/.local/state/lab005/runs/r1/sockets/0/s.sock
(a) its directory mounted read-only at /run/svc, the agent as root (the image default)
    sandbox.start … -> {"out": "agent container got: hello from the host-side container (pid 55); you said 'agent container pid=1 uid=0'; your SO_PEERCRED here: pid=0 uid=0 gid=0\n"}
(b) the same, the agent as the user (999:1000)
    sandbox.start … -> {"out": "agent container got: hello from the host-side container (pid 55); you said 'agent container pid=1 uid=999'; your SO_PEERCRED here: pid=0 uid=999 gid=1000\n"}
(c) the socket file itself as the source, at /run/one.sock
    sandbox.start … -> {"out": "agent container got: hello … you said 'agent container pid=1 uid=999'; your SO_PEERCRED here: pid=0 uid=999 gid=1000\n"}
```

**Observations**

- All three agent containers connected and got the answer: the directory mounted read-only, as the
  agent's root and as uid 999, and the socket file mounted alone.
- The server in the host-side container saw each peer's uid and gid unchanged, but its **pid as 0**.
  The agent container's PID namespace is not visible from the host-side container's, so the kernel
  has no pid to report there.

**Inference**: unix sockets are found by inode, so a bind of the directory or the file is enough,
whatever mount namespace the server lives in. The `pid=0` matters only to code that reads the
peer's pid from SO_PEERCRED. On the host today an agent container's pid is translated to a host
pid. In A′ the host-side container has its own PID namespace, so it gets 0. A grep of the code at
this commit finds SO_PEERCRED read in two places, and both use only the uid:
`src/services/interface/server/__init__.py:554-555` and `src/broker/broker.py:449`. So the 0 costs
nothing today. Pids handed as JSON are ASM-07's.

## Verdict

**Confirmed.**

## Limits

- Nested sandbox (see Setup). A stand-in server, not the sandbox service's real `pass_socket`, and
  one connection each.
- The agent containers ran with `network: none`, as runs do, and with a stand-in image.

## Implications for A′

Run sockets, credproxy and delegation sockets and the gcp-vm socket can live in the host-side
container unchanged, provided their directories are under a same-path mount. A future check that
reads a socket peer's **pid** (none does today) would see 0 for a process in an agent container.
