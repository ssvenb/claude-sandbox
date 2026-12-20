---
tests: [ASM-14]
verdict: confirmed
---

# 014: the host-side container on a Docker daemon with userns-remap

## Assumption

> On a Docker daemon with `userns-remap` set, a root system unit starts the host-side container with the fixed flags (`--user <uid>:<gid> --userns host --network host --init --cap-drop ALL --security-opt no-new-privileges`, same-path mounts), and the container reaches the broker as the user's uid and writes files owned by that uid.

Source: [ASM-14](../../research/assumptions.md), page
[research/docker-stack/findings/04-who-starts.md](../../research/docker-stack/findings/04-who-starts.md)
(the flags: [findings/07-redesign.md § 7.5](../../research/docker-stack/findings/07-redesign.md)).

## Hypothesis

On a daemon with `userns-remap` enabled (subuids 10000..59999), root's `docker run` with the fixed
flags:
- starts the container (`--network host` is allowed because `--userns host` turns remapping off
  for it);
- the real broker's peer is the user's uid (SO_PEERCRED), and the broker serves it;
- a file it writes under `$HOME` is owned by that uid on the host.

The alternative, expected to lose: the same flags without `--userns host`. Docker refuses it, or the
container is seen as a subuid. The hypothesis fails if any of the three points does not hold.

## Criteria

- Confirmed: the container starts with the fixed flags on a remapping daemon, SO_PEERCRED says the
  user's uid, the broker answers `sandbox.create` for a same-path mount the container made, the file is
  owned by the uid on the host, **and** a root **system unit** does the start.
- Refuted: any of these fails.

## Timebox

45 minutes. Used: about 25 (plus the shared work in [017](../017-reboot-no-login/README.md)).

## Setup and versions

- This sandbox: Docker Engine 29.10.2 (runc, cgroup v2, cgroupfs), kernel 6.8.0-136-generic. It is
  itself a **Sysbox** container in a user namespace (uid 0 → 100000, 65536 ids; `/proc` and `/sys`
  carry `sysboxfs` overmounts), with its own dockerd and no systemd PID 1. User `node`, uid 999,
  gid 1000, in the docker group.
- The remapping "host": `docker:dind@sha256:2e5afaf0dca61bfd7da2939d4d446772b9fdcd2f9da0d18a4613d4a454dfb30c`
  (Docker 29.10.2), `--privileged`, dockerd `--userns-remap=default`, `/etc/subuid` and
  `/etc/subgid` set to `dockremap:10000:50000` (the range must fit in the sandbox's 65536 ids), with
  `python3` (3.14.11) from Alpine's apk.
- The host-side image: `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`,
  tagged `claude-sandbox-host:name`. User `name`, uid 999, gid 999 (Alpine's `ping` group 999 removed first).
- The broker: the repository's `src/broker/broker.py` and `sandbox_api.py` at commit 5bfd281b, copied
  at run time (the system under test, not imported), run as root with its **real** binding (no `--no-bind`).
- The root-system-unit half: [017-reboot-no-login](../017-reboot-no-login/README.md) runs the same flags
  from an enabled `claude-sandbox-host@name.service` under systemd as PID 1, with Debian's
  `docker.io` 26.1.5 and `userns-remap: default` in daemon.json.
- Files: [run.sh](run.sh) (outer), [inner.sh](inner.sh) (root on the dind host, playing the unit),
  [client.py](client.py) (in the host-side container), [peercred_server.py](peercred_server.py).
  The dependencies are the two pinned images and apk's python3 ([requirements.txt](requirements.txt) lists them).

## How to run

`./run.sh` (needs Docker that can run `--privileged`; writes [results/run.log](results/run.log)).

## Results

Raw: [results/run.log](results/run.log). Excerpts:

```text
dockerd 29.10.2, security options: [name=seccomp,profile=builtin name=userns name=cgroupns]
srw-------    1 999      0                0 … broker.sock
=== (a) root's unit as sketched: --userns host
  in container: uid=999 gid=999 HOME=/home/name
  host's SO_PEERCRED saw uid 999
  wrote /home/name/lab014/run1/f
  broker sandbox.create -> {"result": {"id": "1092480f…"}}
  on the host: -rw-r--r--    1 999      999             31 … /home/name/lab014/run1/f
=== (b) the alternative: the same flags without --userns host
docker: Error response from daemon: cannot share the host's network namespace when user namespaces are enabled
=== (d) with --userns host: the uid map is the host's
  uid_map:          0     100000      65536
```

and, from [017's log](../017-reboot-no-login/results/run.log), started by root's enabled system unit
on a remapping daemon after a boot:

```text
    docker: 26.1.5+dfsg1 [name=seccomp,profile=builtin name=userns name=cgroupns]
    claude-sandbox-host@name.service: active
    docker inspect: user=1000:1000 userns=host net=host capdrop=[ALL] secopt=[no-new-privileges]
    heartbeat: -rw-r--r-- 1 1000 1000 253 … /home/name/heartbeat
    heartbeat content: {"t": …, "uid": 1000, "broker": "{\"result\":[{… \"tags\":[\"claude-sandbox-host:name\"] …}]}"}
```

Observations:
- (a) With remapping on, the fixed flags start the container. The broker sees uid 999 and creates
  a container with the same-path mount the container made. The file is owned by 999:999 on the host.
- (b) Without `--userns host`, Docker refuses `--network host` on a remapping daemon. So
  `--userns host` is required, not just advisable.
- (b2), (c) and the agent container's start fail here, for a reason of this sandbox: any **remapped**
  container fails with "error mounting "proc" to rootfs … operation not permitted". The kernel
  refuses a new procfs in a further user namespace while Sysbox's overmounts cover the outer `/proc`.
- In 017, root's enabled system unit starts the container on a remapping daemon, with the same
  flags. Its program reaches the broker as uid 1000 and writes a file owned by 1000.

## Verdict

**Confirmed** for what the assumption states: on a remapping daemon, root's system unit starts the
container with the fixed flags. The container reaches the real broker as the user's uid, and its
files under `$HOME` are owned by that uid. `--userns host` is required: without it, Docker refuses
host networking.

## Limits

- Not a real host. The remapping daemon was docker-in-docker (29.10.2) and Debian's docker.io
  26.1.5 under systemd in a privileged container, both nested in a Sysbox sandbox.
- **Not shown here**: how a remapped container is seen (subuid base + uid) when `--userns host` is
  left out *and* host networking is dropped. Remapped containers cannot start in this sandbox (procfs,
  above). [research E1](../../research/docker-stack/experiments/e1-peercred.md) only simulated it with `unshare`.
- For the same reason, the **agent containers** the broker creates on a remapping daemon could not
  be started here. Whether runs work on a remapping host (they are remapped, and read the user's
  same-path files as "other") is a question of today's design too, not of A′. It is untested here.
- The unit's uid and gid were literal values, as install-host.sh would write them.

Command for a real remapping host, to close the remaining gaps (run as root):

```sh
docker info --format '{{.SecurityOptions}}'          # shows name=userns
systemctl start claude-sandbox-host@NAME && docker inspect -f '{{.HostConfig.UsernsMode}} {{.Config.User}}' claude-sandbox-host-NAME
sudo -u NAME ls -ln ~NAME/.local/state/claude-sandbox  # files of the container: owned by NAME's uid
# the alternative: no --userns host, bridge network -> the broker must close the connection
docker run --rm --user $(id -u NAME):$(id -g NAME) -v /run/claude-sandbox:/run/claude-sandbox python:3.12-slim \
  python3 -c 'import socket; s=socket.socket(socket.AF_UNIX); s.connect("/run/claude-sandbox/broker.sock")'
```

## Implications for A′

S1 works on userns-remap hosts as long as root's unit carries `--userns host`. Without it, the
unit fails outright (host networking is refused), so it cannot silently degrade. Put
`--userns host` in the fixed flags unconditionally: it is harmless on a daemon without remapping
(017's unit and the run here use the same flag set).
