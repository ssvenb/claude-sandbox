---
tests: [ASM-35]
verdict: confirmed
---

# 035: root's unit brings the compose stack up at boot, and re-creating one service leaves the runs alone

## Assumption

> A root system unit brings up the user's compose project from root-owned files at boot without the user logged in, and `docker compose up -d --force-recreate <service>` on that project re-creates only that service, leaving the broker-made run containers running and their networks in place.

Source: [ASM-35](../../research/assumptions.md), page
[research/compose-stack/findings/05-who-runs-compose.md](../../research/compose-stack/findings/05-who-runs-compose.md).

## Hypothesis

On a host booted by systemd, with Docker Engine ≥ 28, the compose plugin, root's enabled
`claude-sandbox-stack@name.service` and a root-owned `/etc/claude-sandbox/name/compose.yml`, and with
user `name` never logged in and no lingering, the project's three services run after a reboot. They
run as uid 1000 with the fixed flags and on isolated internal networks. A run container and run
network made outside the compose file (labels as the broker sets them) are left alone by
`docker compose up -d --force-recreate sandbox`: same container id and start time, the network
still there. Only `sandbox` gets a new container id.

The alternative this rules out: compose re-creating or removing containers or networks it did not
make, or re-creating other services.

## Criteria

- Confirmed: after the boot the unit is `active`, `loginctl` lists nobody, the three services run, and
  their heartbeats were written after the boot. After the forced re-creation only `sandbox`'s id
  changes, and the run container and its network are unchanged.
- Refuted: the stack does not come up without a login, or the re-creation touches anything else.
- Inconclusive: the stand-in cannot boot systemd with Engine ≥ 28.

## Timebox

30 minutes. Used: about 15.

## Setup and versions

- The stand-in host, as in [lab/017](../017-reboot-no-login/README.md): `debian:trixie@sha256:a6a49c76…`
  with systemd 257 as PID 1, run `--privileged --cgroupns private` with tmpfs on `/run`, `/run/lock` and
  `/tmp`, and `/var/lib/docker` on a volume, nested in this sandbox (Sysbox, kernel 6.8.0-136-generic).
  `degraded` comes only from kernel-fs mounts and module loading, which a container cannot do.
- Docker **Engine 29.10.2** (API 1.57) and **Docker Compose v5.8.1**: the static binaries and the plugin
  copied from `docker:29-dind@sha256:2e5afaf0…` ([Dockerfile](Dockerfile)), run by
  [docker.service](etc/docker.service) and [docker.socket](etc/docker.socket) under systemd. Debian's
  `docker.io` (26.1.5) is older than the isolated gateway mode.
- Root's unit [claude-sandbox-stack@.service](etc/claude-sandbox-stack@.service): `Type=oneshot`,
  `RemainAfterExit`, `ExecStart=docker compose -p claude-sandbox-%i -f /etc/claude-sandbox/%i/compose.yml up -d`,
  `WantedBy=multi-user.target`.
- [compose.yml](etc/compose.yml), installed `root:root 0644`: design.md's sketch cut to `sandbox`, `agent` and
  `web`. Each runs with user `1000:1000`, `cap_drop: [ALL]`, `no-new-privileges`, `read_only`, `init`
  and `restart: unless-stopped`. The networks are `drv-sandbox`, `drv-agent` and `runless` (internal,
  both gateway modes isolated, IPv6 off, explicit `/28`s) and `front` (published `127.0.0.1:8787`).
  The image `claude-sandbox-host:name` is `python:3.12-alpine@sha256:3ed2b2d6…` retagged. Each service
  writes a heartbeat file into `/home/name`.
- The run: `cs-1000-R1-box` (internal, isolated, `/28`, labels owner, run and kind) and `run-R1`
  (labels owner, run and kind; uid 1000, `--cap-drop ALL`, read-only), made with plain `docker`
  commands standing in for the broker's `network.create` and `stack.run`. `sandbox` and `web` are
  connected to it, as the design does.
- "Reboot": `docker restart -t 60` of the stand-in (SIGRTMIN+3, a clean systemd shutdown, then a fresh boot).

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 1.5 minutes; writes [results/run.log](results/run.log)).

## Results

Raw: [results/run.log](results/run.log).

```text
=== 2. install ...; never log in, never start the stack
    docker: 29.10.2 (API 1.57), Docker Compose version v5.8.1
    compose file: -rw-r--r-- 1 root root 1762 ... /etc/claude-sandbox/name/compose.yml
    linger files: []
    containers before the reboot: [] (none: the stack was never started)
=== 4. after the boot, nobody logged in
    uptime of PID 1: 9 s
    loginctl list-sessions: []  list-users: []  linger: []
    claude-sandbox-stack@name.service: active
    /claude-sandbox-name-sandbox-1 user=1000:1000 capdrop=[ALL] ro=true nets=..._drv-sandbox ..._runless ; hb: 1797789609.0048175 uid=1000
    /claude-sandbox-name-web-1 user=1000:1000 capdrop=[ALL] ro=true nets=..._drv-agent ..._drv-sandbox ..._front ..._runless ; hb: ... uid=1000
    network claude-sandbox-name_drv-sandbox: internal=true ipv6=false map[...gateway_mode_ipv4:isolated ...gateway_mode_ipv6:isolated]; host bridge: br-25aab772ad19 UP fe80::88db:f6ff:fef4:e730/64
    network claude-sandbox-name_front: internal=false ipv6=false map[]; host bridge: br-c0c54899cb4f UP 10.35.1.49/28 fe80::9c95:cff:fe2f:1a22/64
    heartbeats written after the reboot at 1797789599: 1797789609 >= 1797789599
=== 5. a broker-made-style run
  before:
    claude-sandbox-name-sandbox-1: id=8be375a89f3c started=2026-12-20T18:00:04.438575347Z running=true
    claude-sandbox-name-agent-1: id=653d027a16f5 started=2026-12-20T18:00:03.910917009Z running=true
    claude-sandbox-name-web-1: id=c262b3be2145 started=2026-12-20T18:00:02.979212906Z running=true
    run-R1: id=a7e8140f38e0 started=2026-12-20T18:00:10.880142165Z running=true
    cs-1000-R1-box: id=b33518db2a13 members=claude-sandbox-name-sandbox-1,run-R1,claude-sandbox-name-web-1,
=== 6. ... up -d --force-recreate sandbox
     Container claude-sandbox-name-sandbox-1 Recreate / Recreated / Starting / Started
  after:
    claude-sandbox-name-sandbox-1: id=3ef07ab7b93d started=2026-12-20T18:00:12.254508428Z running=true
    claude-sandbox-name-agent-1: id=653d027a16f5 started=2026-12-20T18:00:03.910917009Z running=true
    claude-sandbox-name-web-1: id=c262b3be2145 started=2026-12-20T18:00:02.979212906Z running=true
    run-R1: id=a7e8140f38e0 started=2026-12-20T18:00:10.880142165Z running=true
    cs-1000-R1-box: id=b33518db2a13 members=run-R1,claude-sandbox-name-web-1,
=== 6b. a plain 'up -d' (no --force-recreate; what the unit runs at boot) while web is on the run network too
     Container claude-sandbox-name-agent-1 Running / web-1 Running / sandbox-1 Running
  after: (all ids and start times unchanged)
```

Observations:

- The stack was never started before the reboot. After it, with no session, no user and no linger
  file, root's unit had brought the project up: three containers as uid 1000, with their heartbeats
  written after the boot. The isolated networks' bridges have no IPv4 address. `front` has one, as a
  published network must.
- The forced re-creation changed only `sandbox`'s id. `agent`, `web` and `run-R1` kept their ids and
  start times. `cs-1000-R1-box` kept its id and lost only the old `sandbox` container as a member.
- A plain `up -d` left every service running and unchanged, `web` included, though `web` was on a
  network the compose file does not name. Compose does not treat run networks a service was joined
  to as drift, so the unit's `up -d` at boot and any later one do not cut runs off.

## Verdict

**Confirmed** in a stand-in host (systemd 257 as PID 1, Engine 29.10.2, Compose v5.8.1).

## Limits

- A nested stand-in, not a real host. Its "reboot" is a container restart, as in lab/017. No real
  firmware or kernel boot, no `br_netfilter` (not needed here).
- No userns-remap here (lab/017 covered the unit with it). The run objects were made with `docker`
  commands, not through the broker's new ops.
- After a real reboot the run containers themselves are not restarted (they have no restart policy).
  That is the design's intent, and not tested here.
- Only Compose v5.8.1. An older Compose (v2.x) might compare networks differently on a plain `up -d`.

## Implications

- Root's unit as `Type=oneshot` + `RemainAfterExit` with `docker compose ... up -d` is enough to start
  the stack at boot without the user. Compose's own `restart: unless-stopped` keeps the services up
  after that.
- The broker's `stack.restart` (`up -d --force-recreate <service>`) is safe for runs: it touches no
  container or network outside the file and no other service. The re-created service must reconnect
  itself to its runs' networks, which [032](../032-run-outlives-recreate/README.md) showed.
