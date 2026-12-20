**Feasibility:** doable

# 3. UID and broker access from a container

Code at commit 075e1c18.

## The claim checked

The claim: "The broker identifies its caller from the uid on its socket (SO_PEERCRED)."

**Confirmed.** `peer_uid()` reads `SO_PEERCRED` (`src/broker/broker.py:448-450`), and
`Broker.handle` closes any connection whose uid is not the one user's (`:484-491`). The socket is
`/run/claude-sandbox/broker.sock`, made by root's systemd socket unit with `SocketUser=NAME`,
`SocketMode=0600`, `DirectoryMode=0755` (`install-host.sh`). The service daemons do the same check
for token-less callers (`src/services/interface/server/__init__.py:503-504, 554-555`: "uid … is
not this service's user").

## Experiments

[E1](../experiments/e1-peercred.md) (a test server) and [E2](../experiments/e2-broker-paths.md)
(the real broker):

| Client | SO_PEERCRED uid seen | Result at the broker |
|---|---|---|
| host process, uid 999 | 999 | served |
| container `--user 999:1000`, socket bind-mounted | **999** | **served** (E2 a, d) |
| container `--user 999 --pid host` | 999 | served |
| container `--user 1234` | (no connection) | refused by the socket's mode 0600: EACCES (E2 f) |
| container as root | 0 | passes the socket's mode (DAC override), then **closed by the uid check** (E2 g: connection reset) |
| user namespace whose uid 0 is 50000 outside (what userns-remap, rootless Docker and Sysbox do) | **50000** | would be refused (not the user's uid) |

Two layers protect the broker: the file mode, then SO_PEERCRED. The second holds even for a
root-in-container caller. The kernel reports the peer's credentials "in effect at the time of the
call to connect(2)" (unix(7), accessed 2026-12-20), translated into the reader's user and PID
namespaces (user_namespaces(7): credentials passed over a UNIX domain socket "are translated into
the corresponding values as per the receiving process's user and group ID mappings", accessed
2026-12-20; E1 shows the same for SO_PEERCRED's uid and pid).

**Conclusion (high confidence):** a services container that runs as the user's uid and gid, in
the host's user namespace, with `/run/claude-sandbox/` bind-mounted, reaches the broker as the
user, unchanged. Its files under `$HOME` are owned by that uid, so `Sources.open`'s `st_uid`
check passes too (E2 a).

## What breaks it

| Setting | Effect | Way out |
|---|---|---|
| **userns-remap** (daemon-wide `userns-remap` in daemon.json) | Every container runs in a user namespace: its uid N is subuid-base+N on the host. The broker sees a foreign uid. Files that the container writes are owned by that subuid, so the broker's "not yours" check refuses them. Docker also documents `--pid=host` and `--network=host` as incompatible with remapping | `userns_mode: host` / `--userns=host` on the services container: "To disable user namespaces for a specific container, add the `--userns=host` flag" (docs.docker.com/engine/security/userns-remap/, accessed 2026-12-20). The image's files stay remapped ("ownership of the containers filesystem will still be remapped"), which matters only for setuid binaries |
| **Rootless Docker** | The broker is a rootful-Docker component: with rootless Docker the user owns the daemon and needs no broker at all. Inside a rootless container, uid 0 is the user; uid 999 is a subuid. A services container would have to run as **root inside** to be the user outside, and every `os.getuid()`-based check would see 0 while host files show the user's uid as 0 inside, which is consistent. `--net=host` was RootlessKit's namespace "until Docker Engine v29.5" (rootless troubleshooting page, accessed 2026-12-20) | Out of scope: no broker, so no layer 1 to keep. Say that the stack supports rootful Docker with the broker only |
| **Sysbox** as the services container's runtime | Sysbox "always use[s] _all_ Linux namespaces", the user namespace included (Sysbox security guide, accessed 2026-12-20), so the uid seen is a subuid | Run the services container with the default runtime (runc). Sysbox stays what it is today: the runtime of *agent* containers with the virtualization plugin's docker option |
| Running the container as root | the broker closes the connection (E2 g); host files written are root's | Always `--user <uid>:<gid>`, set by root's unit, not by the image |
| A different uid or gid inside | files land with the wrong owner; the broker refuses them | The same: `--user $(id -u NAME):$(id -g NAME)` |

**Open question (low risk):** a host where the user's uid has no `/etc/passwd` entry inside the
image. Python's `pwd.getpwuid` is used at `plugins/token-auth/plugin.py:118`. The image needs an
entry for that uid (written at start, or a `nss_wrapper`), or the code must tolerate its absence.

## Assumptions to prove

Each is a row of [assumptions.md](../../assumptions.md), with the full wording there. E1–E6 ran in this research's nested sandbox (Docker inside a user namespace), not on a real host and not as `lab/` experiments, so they did not decide the rows. The `lab/` experiments of 2026-12-20 did (ORC-263); their verdicts are in [assumptions.md](../../assumptions.md) and folded in on [lab-verdicts](../lab-verdicts.md).

- **ASM-01**: SO_PEERCRED identifies the user from a container running as their uid. [E1](../experiments/e1-peercred.md) already settles it: a container run with `--user 999` was seen as uid 999. **Lab verdict:** confirmed → doable, [lab/001-peercred](../../../lab/001-peercred/README.md) (2026-12-20).
- **ASM-02**: the real broker serves a container running as the user's uid, and closes one running as root. [E2](../experiments/e2-broker-paths.md) (a), (d) and (g) already settle it, against the real broker in its test mode. **Lab verdict:** confirmed → doable, [lab/002-broker-uid](../../../lab/002-broker-uid/README.md) (2026-12-20).
- **ASM-03**: an `/etc/passwd` entry written at start makes `pwd.getpwuid` work for a uid the image does not know. Not tested: the open question above. **Lab verdict:** confirmed → doable, [lab/003-passwd-entry](../../../lab/003-passwd-entry/README.md) (2026-12-20).
