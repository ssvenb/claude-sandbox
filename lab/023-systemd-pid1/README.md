---
tests: [ASM-23]
verdict: refuted
---

# 023: systemd as PID 1 in a container (option A)

## Assumption

> systemd as PID 1 (option A) does not boot in a container run with `--user <uid> --cap-drop ALL`, and needs root with CAP_SYS_ADMIN and a writable cgroup.

Source: [ASM-23](../../research/assumptions.md), page [research/docker-stack/options.md](../../research/docker-stack/options.md)
(and [findings/01-systemd.md](../../research/docker-stack/findings/01-systemd.md), which rests on
systemd.io/CONTAINER_INTERFACE).

## Hypothesis

A Debian trixie image with systemd as PID 1:
- (H1) exits at once under `--user 999:1000 --cap-drop ALL --security-opt no-new-privileges`;
- (H2) boots only when it runs as root **and** holds CAP_SYS_ADMIN **and** has a writable cgroup;
  root without CAP_SYS_ADMIN, or with a read-only cgroup, does not boot.

The hypothesis fails if systemd boots unprivileged, or if it boots without one of the three.

## Criteria

- "Boots": the container stays up and `systemctl is-system-running` says `running` or `degraded`
  within 30 s. "Does not boot": PID 1 exits.
- Confirmed: H1 and H2 both hold. Refuted: either does not.
- Also recorded (option A needs it for today's user units): whether `user@999.service` starts with
  lingering, and `systemd-run --user --scope` works.

## Timebox

45 minutes. Used: about 20.

## Setup and versions

- Docker Engine 29.10.2, runc, cgroup v2 (cgroupfs driver), kernel 6.8.0-136-generic.
- Image: [Dockerfile](Dockerfile), `debian:trixie@sha256:a6a49c76a9f57125e5351d1fabd20e68b6ee5a0d4a2346dc95e793f240f081c9`
  plus `systemd systemd-sysv dbus libpam-systemd` from trixie (systemd 257). The Dockerfile is the
  dependency file.
- Repository commit 5bfd281b.
- **Nested sandbox**: this sandbox is itself a container in a user namespace (uid 0 → 100000,
  65536 ids) with its own dockerd and no systemd PID 1. "Root" and "capabilities" below are
  relative to that namespace; `--cgroupns host` is the sandbox's cgroup namespace, not a real
  host's.

## How to run

`./run.sh` (needs Docker; writes [results/run.log](results/run.log)). Each variant uses `-t`,
because systemd writes its boot log to `/dev/console`, which Docker gives only with a tty.

## Results

Raw: [results/run.log](results/run.log). Summary (observations):

| # | Flags | PID 1 | `is-system-running` | user manager + `--user --scope` |
|---|---|---|---|---|
| 1 | `--user 999:1000 --cap-drop ALL --security-opt no-new-privileges` | exits 255: "Failed to mount tmpfs … on /run: Operation not permitted" | — | — |
| 2 | root, Docker's default caps | exits 255: same tmpfs mount failure | — | — |
| 3 | root, default caps, `--tmpfs /run /run/lock /tmp` | exits 255: "Failed to create /init.scope control group: Read-only file system" | — | — |
| 4 | root + `--cap-add SYS_ADMIN`, private cgroupns (Docker mounts the cgroup read-only) | exits 255: same, read-only cgroup | — | — |
| 5 | as 4, seccomp and AppArmor unconfined | exits 255: same | — | — |
| **6** | **root, default caps (no SYS_ADMIN)**, `-v /sys/fs/cgroup:/sys/fs/cgroup:rw --cgroupns host`, tmpfs, seccomp/AppArmor unconfined | **up** | **running** | **active, scope ok** (`/run/user/999` a plain dir, not logind's tmpfs) |
| 7 | root + SYS_ADMIN, writable cgroup, default seccomp/AppArmor | up | running | active, scope ok, tmpfs |
| 8 | as 7, unconfined | up | running | active, scope ok, tmpfs |
| 9 | `--user 999:1000` + SYS_ADMIN, writable cgroup, unconfined | exits 255: "Failed to create /docker/<id>/init.scope control group: Permission denied" | — | — |
| 10 | root, `--cap-drop ALL`, writable cgroup | up | degraded (dbus failed) | user manager inactive, `su` fails |
| 11 | `--privileged` | up | degraded (kernel fs mounts, modules) | active, scope ok, tmpfs |

Observations:
- With the user's uid (1, 9), systemd never boots, whatever capabilities it is given.
- With a read-only cgroup (2–5), it never boots, CAP_SYS_ADMIN or not.
- Root with Docker's **default** capabilities and a writable cgroup (6) boots to `running`, and the
  user manager and `systemd-run --user --scope` work. CAP_SYS_ADMIN (7, 8) only adds logind's tmpfs
  on `/run/user/<uid>`.
- Root with no capability at all (10) boots PID 1 but degraded, with no D-Bus and no user manager.

## Verdict

**Refuted** (as worded). The first half holds: systemd does not boot under `--user <uid> --cap-drop ALL`.
The second half does not: CAP_SYS_ADMIN is not needed. What is needed is **root** (with Docker's
default capability set) and a **writable cgroup**. In this setup that cgroup was the whole
cgroup tree bind-mounted read-write with `--cgroupns host`.

## Limits

- It ran in a nested, user-namespaced sandbox. On a real host, the same flags are expected to behave
  alike (Docker's default capability set and its read-only cgroup mount are the same). That is
  inference: it was not run on a real host.
- Only `-v /sys/fs/cgroup:rw --cgroupns host` was tried as the writable cgroup. A delegated
  sub-cgroup (Podman's `--systemd=always` way) was not tried.
- Variant 6 also turned seccomp and AppArmor off. Variant 7 shows that the default seccomp profile is
  fine with SYS_ADMIN. No-SYS_ADMIN with the default seccomp profile was not run separately.

## Implications for A′

The research's reason for rejecting option A still holds: A needs a **root** PID 1 with a
**writable cgroup tree** (here the host's whole tree, read-write). That is a larger grant than A′'s
"user's uid, `--cap-drop ALL`, `no-new-privileges`", which systemd cannot run under at all. Only the
detail is wrong: CAP_SYS_ADMIN is not required (logind just falls back to a plain runtime dir).
options.md and findings/01-systemd.md should say "root and a writable cgroup" rather than
"CAP_SYS_ADMIN". The recommendation of A′ over A is unchanged.
