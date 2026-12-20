---
tests: [ASM-15]
verdict: confirmed
---

# 015: the user builds `claude-sandbox-host:<NAME>` through the broker's `image.build`

## Assumption

> A user outside the docker group can build `claude-sandbox-host:<NAME>` through the broker's existing `image.build` op.

## Source

[ASM-15](../../research/assumptions.md), page
[docker-stack/findings/04-who-starts.md](../../research/docker-stack/findings/04-who-starts.md). No
wiki experiment ran it. E2 (e) showed only that `sandbox.create` refuses other image names.

## Hypothesis

`claude-sandbox-host:node` fits the broker's `IMAGE_TAG` pattern (`claude-sandbox-[a-z0-9._-]+`
plus a tag). So a client with no access to Docker (no socket, no docker group) streams a build
context as a GNU tar over the broker's socket, and the broker, as root, builds and tags the image,
labelled with the caller's uid. `image.list` then shows it. A tag outside the pattern is refused. It
fails if the build is refused or fails, or the image is not listed.

## Criteria

- **Confirmed**: the build exits 0, `image.list` returns the image with tag
  `claude-sandbox-host:node` and `claude-sandbox.owner=999`, and the client had no Docker access
  of its own.
- **Refuted**: the tag is refused, or the build cannot complete through the op.

## Timebox

1 hour. Used: about 25 minutes.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2, cgroupfs driver), kernel 6.8.0-136-generic, on 2026-12-20.
- Image `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`
  (Python 3.12.16), for the host-side container, the agent containers (retagged
  `claude-sandbox-lab015:latest` so that the broker takes it) and the root helper.
- The system under test: the repository's `src/broker/broker.py` and `sandbox_api.py` at commit
  `5bfd281b`, copied at run time into a root-owned `/usr/local/lib/claude-sandbox-lab015/` (0755,
  files 0644) and run as root with `python3 -I broker.py --user node`, as `install-host.sh` installs
  it; its socket `/run/claude-sandbox-lab015/broker.sock` (mode 0600, owned by `node`, in a 0755
  directory: the socket unit's `SocketMode=0600`, `SocketUser=`, `DirectoryMode=0755`) and its stage
  directory `/run/claude-sandbox-broker-lab015`. **Real binding** (no `--no-bind`): what Docker is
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
- The client is a container as uid 999:1000 with S1's flags and **no** Docker socket, Docker CLI or
  docker group (`id` shows `groups=1000`). It stands for "a user outside the docker group". The
  sandbox's user `node` itself is in the sandbox's docker group, used only to run the root broker
  and to read Docker's view afterwards.
- The context ([context/Dockerfile](context/Dockerfile)) builds from the pinned, already present
  base, so nothing is pulled. It packs as layer 2 packs one, in GNU tar format ([pack.py](pack.py)).

## How to run

```sh
./run.sh        # writes results/run.log
```

## Results

Raw logs: [results/run.log](results/run.log), and the first, failed attempt
[results/run-0-pax-tar-failed.log](results/run-0-pax-tar-failed.log). Excerpt:

```text
(a) who the client is, and that it has no Docker of its own
uid=999 gid=1000 groups=1000
ls: cannot access '/var/run/docker.sock': No such file or directory
no docker CLI
(b) image.build --tag claude-sandbox-host:node, the context streamed through the broker
    image.build … -> {"err": "#0 building with \"default\" instance using docker driver\n\n#1 [internal] load remote build context\n"}
    …
    image.build … -> {"err": "…#6 naming to docker.io/library/claude-sandbox-host:node done\n"}
    image.build … -> {"exit": 0}
(c) image.list, through the broker
    image.list … -> {"result": [{"id": "sha256:11d60c90…", "tags": ["claude-sandbox-host:node"], "labels": {"claude-sandbox.lab": "015", "claude-sandbox.owner": "999"}, …}]}
(d) image.build with a tag outside claude-agent / claude-sandbox-* (lab015-host:node)
    image.build … -> {"error": "refused: image tag 'lab015-host:node'", "refused": true}
(f) root (as root's unit would) runs the built image with S1's flags
    built through the broker's image.build
    Python 3.12.16
    uid=999 gid=1000 groups=1000
```

**Observations**

- The build ran through the broker and exited 0. `image.list` through the broker shows the image,
  its tag, and `claude-sandbox.owner=999`, which the broker set.
- `lab015-host:node` was refused before any build.
- The image built this way runs under S1's flags as uid 999 (f).
- The first attempt packed the context in Python's default PAX format. Docker took the stream for a
  Dockerfile and failed ("unknown instruction: ././@PaxHeader"). Layer 2's `pack()` uses GNU format
  for exactly this reason (its comment). The fixed packer builds.

**Inference**: `image.build` already serves the host image. No L1 change is needed to build it.

## Verdict

**Confirmed.**

## Limits

- Nested sandbox (see Setup). A tiny stand-in image, not the real ~300–500 MB host image (ASM-21's).
  Size and time through the broker's stream were not measured.
- **Not tested, an inference with a security bearing**: Docker's tags are global to the daemon. On a
  host with two users, each with a broker, user B's broker would also accept the tag
  `claude-sandbox-host:A`, and root's unit for A would then run B's image as A's uid. The image's
  `claude-sandbox.owner` label (the builder's uid, set by the broker, not the client) tells them
  apart. Root's unit should check that label (or run by the image id that it recorded), not trust
  the tag alone. A person can check it on a two-user host: as user B,
  `claude-sandbox`'s client `image.build` with tag `claude-sandbox-host:A`, then
  `docker image inspect -f '{{index .Config.Labels "claude-sandbox.owner"}}' claude-sandbox-host:A`.

## Implications for A′

S1 can let the user (or install.sh) build `claude-sandbox-host:<NAME>` with the existing op, and
root's unit only runs it. Root's unit should check the image's owner label against the user's uid
before running it, because the tag namespace is shared.
