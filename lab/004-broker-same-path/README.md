---
tests: [ASM-04]
verdict: confirmed
---

# 004: the broker takes same-path sources made in the host-side container, and refuses the others

## Assumption

> The broker accepts as a mount source a directory that the host-side container created under a path bind-mounted at its identical host path, and refuses a path that exists only inside the container or is named by a different in-container path.

## Source

[ASM-04](../../research/assumptions.md), page
[docker-stack/findings/02-same-paths.md](../../research/docker-stack/findings/02-same-paths.md). It
rebuilds the wiki's [E2](../../research/docker-stack/experiments/e2-broker-paths.md) (a), (b) and (c)
with the broker as root and real binding, and adds case (d), the "dangerous" case the findings page
names only as inference, and (e), a symlink.

## Hypothesis

The broker resolves every source in the host's mount namespace. So (a) a directory made in the
container under the same-path `$HOME` mount is taken and its content is what the container wrote;
(b) a path only the container has is refused; (c) a host directory named by a different in-container
path is refused; and (d) a different in-container path that also exists on the host is **taken**,
mounting the host's directory of that name, not the one the service wrote. It fails if (a) is
refused, or (b) or (c) is taken.

## Criteria

- **Confirmed**: (a) accepted, and the agent container reads what the host-side container wrote;
  (b) and (c) refused.
- **Refuted**: (a) refused or reads other content; or (b) or (c) accepted.
- (d) and (e) do not decide the verdict. They record how the same-path rule fails.

## Timebox

1 hour. Used: about 20 minutes.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2, cgroupfs driver), kernel 6.8.0-136-generic, on 2026-12-20.
- Image `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`
  (Python 3.12.16), for the host-side container, the agent containers (retagged
  `claude-sandbox-lab004:latest` so that the broker takes it) and the root helper.
- The system under test: the repository's `src/broker/broker.py` and `sandbox_api.py` at commit
  `5bfd281b`, copied at run time into a root-owned `/usr/local/lib/claude-sandbox-lab004/` (0755,
  files 0644) and run as root with `python3 -I broker.py --user node`, as `install-host.sh` installs
  it; its socket `/run/claude-sandbox-lab004/broker.sock` (mode 0600, owned by `node`, in a 0755
  directory: the socket unit's `SocketMode=0600`, `SocketUser=`, `DirectoryMode=0755`) and its stage
  directory `/run/claude-sandbox-broker-lab004`. **Real binding** (no `--no-bind`): what Docker is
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
- `/var/tmp` is an allowed root of the broker on the host and is **not** mounted into the host-side
  container (A′ mounts `$HOME`, `/tmp` and `/run/claude-sandbox`), so it gives case (b) a path that
  is under an allowed root yet exists only in the container.

## How to run

```sh
./run.sh        # writes results/run.log
```

## Results

Raw log: [results/run.log](results/run.log). Excerpt:

```text
(a) a directory the host-side container made under $HOME, mounted at its own path
    sandbox.create … -> {"result": {"id": "07cadf20…"}}
    sandbox.start … -> {"out": "written-in-the-host-side-container\n"}
(b) a path that exists only inside the container (its own /var/tmp, an allowed root on the host, not mounted)
    sandbox.create … -> {"error": "refused: mount source '/var/tmp/lab004-only-here': No such file or directory", "refused": true}
(c) a host directory named by a different in-container path (/state), not under an allowed root
    sandbox.create … -> {"error": "refused: mount source '/state/run2': outside the directories the broker mounts from (/home/node, /tmp, /var/tmp)", "refused": true}
(d) a host directory (…/lab004/real) mounted at a different in-container path that ALSO exists on the host (…/lab004/decoy)
    in the container, …/lab004/decoy/f: written-in-the-host-side-container
    sandbox.create … -> {"result": {"id": "1d5d8353…"}}
    sandbox.start … -> {"out": "the host's own decoy, never written by the services\n"}
    on the host: …/real/f: written-in-the-host-side-container; …/decoy/f: the host's own decoy, never written by the services
(e) a symlink the container made, at the same path, pointing at (a)'s directory
    sandbox.create … -> {"error": "refused: mount source '/home/node/.local/state/lab004/link': a symlink", "refused": true}
```

**Observations**: (a) taken, with the content written in the container; (b) refused, "No such file
or directory"; (c) refused, "outside the directories the broker mounts from"; (d) **taken without
any error**, and the agent container saw the host's `decoy`, not what the service had written; (e)
refused, as on the host.

**Inference**: the broker cannot tell what a container's path means. It checks the host's path of
that name. Cases (b) and (c) are benign, because the run fails loudly. Case (d) is silent and
mounts the wrong directory. That is why the same-path rule must be exact, which ASM-24's start-up
check is meant to guard.

## Verdict

**Confirmed.** The broker takes same-path sources and refuses container-only and differently-named
paths. Case (d) confirms the findings page's warning, so the rule cannot be loosened.

## Limits

- Nested sandbox (see Setup). The broker's path checks run as root in the sandbox's mount
  namespace, which is what the host-side container's bind mounts come from, as on a real host.
- One source per case. The full list of a session's sources is ASM-08's.

## Implications for A′

Same-path mounts work with the unchanged broker. Every path the services hand it must be mounted at
its **identical** path, never at another path that might also exist on the host (d). Keep
`--userns host` (the files' owner must be the user, see ASM-02) and add a start-up check that a
mount is really the host's path (ASM-24).
