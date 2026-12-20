---
tests: [ASM-06]
verdict: confirmed
---

# 006: a listening socket handed with SCM_RIGHTS across containers

No wiki experiment ran this; the wiki rested it on unix(7) ([findings/02-same-paths.md](../../research/docker-stack/findings/02-same-paths.md)).
It matters for option B (`pass_socket`, SBX-06, crossing containers); in A′ the handoff stays in one container.

## Assumption

> A listening socket's descriptor sent with SCM_RIGHTS from a process in one container to a process in another container (separate mount and PID namespaces), over a unix socket both reach, can accept connections in the receiver.

Source: [ASM-06](../../research/assumptions.md), page [findings/02-same-paths.md](../../research/docker-stack/findings/02-same-paths.md).

## Hypothesis

Container 1 makes two listeners (TCP on its own `127.0.0.1`, and a unix socket under its private
`/tmp/private`), sends both with SCM_RIGHTS over a unix socket in a shared bind-mounted directory to
container 2, and closes its own copies. Container 2 (its own mount, PID and network namespaces)
accepts a connection on each. It fails if `recv_fds` gives no usable descriptor or `accept()` fails
or never returns.

## Criteria

- **Confirmed**: the receiver accepts one connection on each handed listener, and the client gets
  the receiver's answer, while the sender holds no socket descriptor any more.
- **Refuted**: the descriptors do not arrive, or accept fails or times out (30 s).

Control (expected to lose): a client in the receiver's own network namespace dials the TCP port and
is refused, showing the listener is bound in the sender's namespace, not the receiver's.

## Timebox

30 minutes. Used: about 15.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2), kernel 6.8.0-136-generic.
- `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`, both
  containers `--user 999:1000`, default bridge network each (so separate net namespaces too).
  Standard library only (`socket.send_fds`/`recv_fds`), `deps.txt`.
- Nested sandbox: this sandbox is a container in a user namespace (uid 0 → 100000, 65536 ids) with its
  own dockerd; user `node` uid 999 gid 1000 in the docker group.
- `sender.py` (container `lab006-sender`), `receiver.py` (`lab006-receiver`), `client.py` run by
  `docker exec` in the sender's namespaces. The handoff socket is `/tmp/lab006/handoff.sock`.

## How to run

`./run.sh` (output in `results/run.log`).

## Results

Raw: [results/run.log](results/run.log).

```text
lab006-sender namespaces: mnt:[4026532516] pid:[4026532584] net:[4026532784]
lab006-receiver namespaces: mnt:[4026532840] pid:[4026532980] net:[4026532982]
--- a client in the receiver's own namespaces, TCP 127.0.0.1:49503 (control: its loopback is another one)
  refused: [Errno 111] Connection refused
--- a client in the sender's namespaces (where the listeners were made), which no longer holds them
client: tcp answer: 'hello from receiver pid 1'
client: unix answer: 'hello from receiver pid 1'
sender: its open socket descriptors now: [] (none: only the receiver holds the listeners)
receiver pid=1 got b'tcp,unix': tcp ('127.0.0.1', 49503), unix '/tmp/private/l.sock'; /tmp/private exists here: False
receiver: accepted on the tcp listener: 'client via tcp'
receiver: accepted on the unix listener: 'client via unix'
```

(Namespace ids and the port vary run to run; results/run.log holds the latest run, with the same outcome.)

**Observations**: the two containers have different mount, PID and net namespaces. The receiver got
both descriptors, and accepted a connection on each while the sender held none. The unix listener's
path does not exist in the receiver's mount namespace, yet it accepts on it. The TCP listener stays
bound in the sender's network namespace: the receiver's own loopback is refused.

**Inference**: a handed listening socket keeps the namespaces it was bound in; the receiver serves
whoever connects there. For `pass_socket`, clients connect to the path in the agent container's
mounts, so where the receiver lives does not matter.

## Verdict

**Confirmed.**

## Limits

- Nested sandbox (one user namespace for both containers); kernel behaviour is the same on a host,
  but it was not run there.
- Stand-ins for `wire.py`'s handoff, not the real sandbox service and run job.

## Implications for A′

None needed in A′ (one container). For option B it removes one objection: `pass_socket` and
`open_run`'s stdout/stderr handoffs would work across containers. B's blockers remain the pid in
JSON (ASM-07) and `Popen` across containers.
