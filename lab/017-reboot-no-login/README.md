---
tests: [ASM-17]
verdict: confirmed
---

# 017: after a reboot, root's unit runs the host side with nobody logged in

## Assumption

> After a reboot, the host-side container that root's unit starts runs while the user is not logged in and has no lingering set.

Source: [ASM-17](../../research/assumptions.md), page
[research/docker-stack/findings/07-redesign.md](../../research/docker-stack/findings/07-redesign.md) (§ 7.2, § 7.5).

## Hypothesis

On a host booted by systemd, where Docker and root's enabled `claude-sandbox-host@NAME.service`
(`WantedBy=multi-user.target`) are installed, and user NAME has no lingering and never logs in:
after a reboot the container `claude-sandbox-host-NAME` runs as NAME's uid, reaches the broker, and
writes into NAME's home. `loginctl` lists no session and no user.

The alternative, expected to lose: a **user** unit of NAME (today's deployment, `default.target`)
without lingering does not start until NAME logs in.

The hypothesis fails if the container is not running after the boot, or only runs once a session exists.

## Criteria

- Confirmed: after the boot, with `loginctl list-sessions` and `list-users` empty and no linger file,
  the unit is `active`, the container runs with the fixed flags, and its heartbeat, written after the
  boot, is owned by the uid and carries the broker's answer.
- Refuted: it is not running, or it runs only after a login.
- Inconclusive: the stand-in cannot boot systemd and Docker.

## Timebox

45 minutes. Used: about 30.

## Setup and versions

- This sandbox: Docker Engine 29.10.2, kernel 6.8.0-136-generic. It is a Sysbox container in a
  user namespace (uid 0 → 100000, 65536 ids) with its own dockerd and no systemd PID 1, so it cannot
  itself be rebooted.
- **The stand-in host**: [Dockerfile](Dockerfile), `debian:trixie@sha256:a6a49c76a9f57125e5351d1fabd20e68b6ee5a0d4a2346dc95e793f240f081c9`
  with systemd 257, `libpam-systemd`, `docker.io` and `docker-cli` (26.1.5+dfsg1), python3, procps.
  It runs `--privileged --cgroupns private` with tmpfs on `/run`, `/run/lock` and `/tmp`, and
  `/var/lib/docker` on a volume. systemd boots as PID 1, `degraded` only by kernel-fs mounts and
  module loading, which a container cannot do (see [023](../023-systemd-pid1/README.md)).
- In it, as install-host.sh would set it up: user `name` (uid/gid 1000), Docker with
  `{"userns-remap": "default"}` (subuids 10000..59999, so this run covers [ASM-14](../014-userns-remap-unit/README.md)'s
  unit half too), and the real broker (`src/broker/` at commit 5bfd281b, copied root-owned to
  `/opt/broker`) as a root system service [lab-broker.service](lab-broker.service). On a real host,
  install-host.sh's socket unit activates it instead. [claude-sandbox-host@.service](claude-sandbox-host@.service)
  is the unit of findings 7.5 with this stand-in's values, enabled as `claude-sandbox-host@name`.
- The host-side image `claude-sandbox-host:name` ([host-image/](host-image/Dockerfile)): `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`
  plus [heartbeat.py](host-image/heartbeat.py). Every 2 s it writes `$HOME/heartbeat` with the time,
  its uid and the broker's answer to `image.list`.
- The alternative: [user-heartbeat.service](user-heartbeat.service), a user unit of `name`, enabled
  by a `default.target.wants` link.
- "Reboot": `docker restart -t 60` of the stand-in. systemd gets SIGRTMIN+3 (a clean shutdown); on
  the fresh boot, `/run` and `/tmp` start empty and PID 1 is new.

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 1 minute; writes [results/run.log](results/run.log)).

## Results

Raw: [results/run.log](results/run.log). After the reboot:

```text
    uptime of PID 1 (boot): 8 s
    loginctl list-sessions: []
    loginctl list-users: []
    linger files: []
    user@1000.service: inactive
    claude-sandbox-host@name.service: active
    docker ps:
claude-sandbox-host-name Up 6 seconds claude-sandbox-host:name
    docker inspect: user=1000:1000 userns=host net=host capdrop=[ALL] secopt=[no-new-privileges]
    processes of uid 1000 (seen from the host):  1701 name /sbin/docker-init -- python3 /heartbeat.py; 1776 name python3 /heartbeat.py;
    heartbeat: -rw-r--r-- 1 1000 1000 253 Dec 20 14:48 /home/name/heartbeat
    heartbeat content: {"t": 1797778087.34…, "uid": 1000, "broker": "{\"result\":[{… \"tags\":[\"claude-sandbox-host:name\"] …}]}"}
    user-unit heartbeat (the alternative): cat: /home/name/user-heartbeat: No such file or directory
    heartbeat written after the reboot: yes (1797778087 >= 1797778078)
=== 5. control: the user logs in once (a login session), so the user unit starts
    loginctl list-sessions while logged in: [c1 1000 name - 1928 background - no - / c2 1000 name - 1998 manager - no -]
    user-unit heartbeat: 1797778092
```

Observations:
- Before the reboot the units were only enabled, and the host-side container had never run.
- After the boot, with no session, no logged-in user and no linger file, root's unit was `active`.
  The container ran as 1000:1000 with the fixed flags, wrote a heartbeat after the boot owned by
  1000, and got an answer from the broker.
- The user unit (the alternative) did not run until `name` logged in once (step 5). Then it did.
  That is today's need for lingering.

## Verdict

**Confirmed**, within the limits below: root's system unit starts the host-side container at boot,
independently of any login and of lingering.

## Limits

- **Not a real host reboot**: a full userspace boot of systemd 257 as PID 1 inside a privileged
  container (fresh PID 1, empty `/run` and `/tmp`, Docker started by systemd), nested in a Sysbox
  sandbox. Firmware, the kernel's boot and hardware ordering (a slow `network-online`, disks) are not
  covered.
- The broker ran as a plain system service, not socket-activated as install-host.sh sets it up.
  The unit's `After=` names it, and a socket unit would be ready at least as early.
- Inference, not tested: the unit's ordering only needs `docker.service` (and the broker's socket);
  logind plays no part, which is why the result should carry over.

Command a person can run on a real host to settle it fully:

```sh
sudo loginctl disable-linger NAME; ls /var/lib/systemd/linger   # NAME not listed
sudo systemctl enable claude-sandbox-host@NAME.service
sudo reboot
# then, logged in as another admin (not NAME), e.g. over ssh:
systemctl status claude-sandbox-host@NAME.service
loginctl list-sessions; loginctl list-users      # NAME absent
sudo docker ps --filter name=claude-sandbox-host-NAME
sudo -u NAME ls -l ~NAME/.local/state/claude-sandbox   # its sockets, made after the boot
```

## Implications for A′

A′ with S1 removes lingering and the user systemd manager from the host's requirements (SVC-04's
lingering check can go), as findings 7.2 says. The alternative shows the other side: a user-unit
deployment without lingering waits for a login.
