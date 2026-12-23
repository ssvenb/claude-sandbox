# Lab

The PoC engineer's experiments, one directory each (`<NNN>-<slug>/`: README.md, run.sh, results/).
Here each experiment's number is the ID of the assumption it tests, ASM-nn of
[research/assumptions.md](../research/assumptions.md), from the docker-stack research (001–024) and the session-cards research (039)
([research/docker-stack/](../research/docker-stack/index.md)). All ran on 2026-12-20 in a nested sandbox
(Docker 29.10.2 in a user namespace, kernel 6.8.0), not on a real host; each README says what that limits.

| Experiment | Tests | Assumption (short) | Verdict | Date |
|---|---|---|---|---|
| [001-peercred](001-peercred/README.md) | ASM-01 | SO_PEERCRED reports a `--user uid:gid` container as that uid and gid | confirmed | 2026-12-20 |
| [002-broker-uid](002-broker-uid/README.md) | ASM-02 | the real broker serves a uid:gid container and closes a root one | confirmed | 2026-12-20 |
| [003-passwd-entry](003-passwd-entry/README.md) | ASM-03 | an `/etc/passwd` entry for the uid makes `pwd.getpwuid` work (build-time entry recommended) | confirmed | 2026-12-20 |
| [004-broker-same-path](004-broker-same-path/README.md) | ASM-04 | the broker accepts same-path sources made in the container, refuses container-only or renamed paths | confirmed | 2026-12-20 |
| [005-socket-into-agent](005-socket-into-agent/README.md) | ASM-05 | a socket served in the host-side container is reachable from an agent container | confirmed | 2026-12-20 |
| [006-scm-rights](006-scm-rights/README.md) | ASM-06 | a listening socket passed with SCM_RIGHTS across containers accepts connections | confirmed | 2026-12-20 |
| [007-pid-json](007-pid-json/README.md) | ASM-07 | a pid as a JSON number crosses only a shared PID namespace | confirmed | 2026-12-20 |
| [008-session-mount-sources](008-session-mount-sources/README.md) | ASM-08 | `$HOME`, `/tmp`, `/run/claude-sandbox` at same paths cover every mount source of a session | inconclusive | 2026-12-20 |
| [009-loopback-reach](009-loopback-reach/README.md) | ASM-09 | host networking reaches `127.0.0.1`-published ports, a bridge does not | confirmed | 2026-12-20 |
| [010-loopback-listen](010-loopback-listen/README.md) | ASM-10 | a host-networked server on `127.0.0.1` is reached from the host, not from a bridge | confirmed | 2026-12-20 |
| [011-hostname](011-hostname/README.md) | ASM-11 | host networking keeps the host's `gethostname()` (gcp-vm `host_id`) | confirmed | 2026-12-20 |
| [012-jobs-no-systemd](012-jobs-no-systemd/README.md) | ASM-12 | the job runner works without systemd (no scopes, answers, timeout kill) | confirmed | 2026-12-20 |
| [013-holder-survives-restart](013-holder-survives-restart/README.md) | ASM-13 | holder and run job survive a supervisor restart of the real sandbox daemon, which takes the run back | confirmed | 2026-12-20 |
| [014-userns-remap-unit](014-userns-remap-unit/README.md) | ASM-14 | on a userns-remap daemon, the fixed flags with `--userns host` reach the broker as the uid | confirmed | 2026-12-20 |
| [015-image-build-host](015-image-build-host/README.md) | ASM-15 | the user builds `claude-sandbox-host:NAME` through the broker's `image.build` | confirmed | 2026-12-20 |
| [016-setuid-capdrop](016-setuid-capdrop/README.md) | ASM-16 | a user-built image under `--user`, `--cap-drop ALL`, `no-new-privileges` gains nothing | confirmed | 2026-12-20 |
| [017-reboot-no-login](017-reboot-no-login/README.md) | ASM-17 | root's unit starts the host-side container after a reboot with no login and no lingering | confirmed | 2026-12-20 |
| [018-update-via-supervisor](018-update-via-supervisor/README.md) | ASM-18 | the web UI's update restarts every program, itself last, via the supervisor; sessions survive | confirmed | 2026-12-20 |
| [019-update-in-container](019-update-in-container/README.md) | ASM-19 | `git pull --ff-only`, the uv sync and the web build work in the container as the uid | confirmed | 2026-12-20 |
| [020-thin-cli](020-thin-cli/README.md) | ASM-20 | `drivers/cli` attaches with the host's system `python3` alone to a daemon in the container | confirmed | 2026-12-20 |
| [021-host-image](021-host-image/README.md) | ASM-21 | one image holds every host program, each starting as the uid with no capabilities | confirmed | 2026-12-20 |
| [022-container-venv](022-container-venv/README.md) | ASM-22 | a container-only `UV_PROJECT_ENVIRONMENT` keeps the shared checkout usable; a shared `.venv` does not | confirmed | 2026-12-20 |
| [023-systemd-pid1](023-systemd-pid1/README.md) | ASM-23 | systemd as PID 1 fails unprivileged and needs root, CAP_SYS_ADMIN and a writable cgroup | refuted | 2026-12-20 |
| [024-same-path-marker](024-same-path-marker/README.md) | ASM-24 | a marker's device and inode tell a same-path mount from a missing or different one | confirmed | 2026-12-20 |
| [039-popover-hint](039-popover-hint/README.md) | ASM-39 | `popover=hint` + `interestfor` opens a card on hover and focus without JS in Chromium, Firefox, WebKit | refuted (Chromium only; JS fallback works in all three) | 2026-12-20 |
