**Feasibility:** doable

# 5. Who runs `docker compose`

Builds on docker-stack's [04-who-starts](../../docker-stack/findings/04-who-starts.md) and its
lab verdicts: lab/014 (ASM-14, root's unit on a userns-remap daemon), lab/015 (ASM-15, the user
builds `claude-sandbox-host:<NAME>` through `image.build`), lab/016 (ASM-16, a user-built image
under `--user`, `--cap-drop ALL`, `no-new-privileges` gains nothing) and lab/017 (ASM-17, root's
unit starts it after a reboot with no login). All four were confirmed.

## The constraint

`docker compose` talks to the Docker daemon's socket, which needs "either `root` permission, or
`docker` group membership" (dockerd reference). The user is not in the docker group (SEC-17).
**Fact** (docker-stack 04, broker docstring): a compose file the user can write, run by root, is
docker-group membership (`privileged: true`, `/:/host`).

## Options

| | How | For | Against |
|---|---|---|---|
| **R1. Root's system unit** (recommended) | install-host.sh renders `/etc/claude-sandbox/<NAME>/compose.yml` (root-owned, 0644) from a template in root's copy of the code. It fills in only the uid, gid, `$HOME`, the image tag and the networks' names. A unit `claude-sandbox-stack@NAME.service` runs `docker compose -p claude-sandbox-<NAME> -f … up` | no L1 change for start-up; boots without a login (as ASM-17 showed for `docker run`) | restarting or updating a service needs root, or an L1 op (R2) |
| R2. A broker op runs compose | `stack.up`, `stack.restart(service)`, `stack.down`: the broker runs `docker compose` with the **root-owned** file, the service name checked against the file's own list | the web UI's update restarts services without sudo | a typed op whose argv the broker builds from a fixed file is within rule 28. It widens the root surface a little |
| R3. The broker creates each static container itself (no compose) | `stack.run` for each service, in the same fixed shape as the per-run containers | one mechanism for static and per-run containers | contradicts "one docker compose file starts everything" |
| R4. The user's own rootless Docker | — | — | rootless needs a user systemd and lingering again (docker-stack 04, S3), and agent containers are on the root daemon: two daemons and no shared networks |

**Recommendation: R1 for start-up, plus R2's `stack.restart(service)` for the web UI's update**
(confidence: medium-high). The compose file and its flags live only in root-owned files. The
user's influence is limited to the image's *contents*, which they already control today as their
own uid (ASM-16), and to which service to restart.

**Fact** ([lab/035](../../../lab/035-root-unit-compose/README.md)): a `Type=oneshot` unit with
`RemainAfterExit=yes` running `docker compose … up -d` brought the stack up with no login, and
`restart: unless-stopped` kept the services up after that. `up -d --force-recreate <service>` touched
no other service, run container or network. Run containers have no restart policy, so after a real
reboot they do not come back: by intent, not tried there. An older Compose (v2.x) was not tried.

**What the compose file may not hold** (the check install-host.sh's renderer and a unit test keep):
`privileged`, `cap_add`, `network_mode: host`, `pid: host`, `userns_mode` other than `host`,
`devices`, any `volumes` source outside the user's roots (as `Sources.open`, `src/broker/broker.py:116-132`),
and the Docker socket. Every service: `user: <uid>:<gid>`, `cap_drop: [ALL]`,
`security_opt: [no-new-privileges]`, `init: true`, `read_only: true` where it can.

## Updates

- **Code updates**: bind-mount the checkout as A′ does (docker-stack's
  [07-redesign](../../docker-stack/findings/07-redesign.md), lab/019 and lab/022 confirmed). The web
  UI then calls `stack.restart(service)` for each service and itself last. Run containers are not
  part of the project, so they live on (ASM-32).
- **Image updates**: the user builds `claude-sandbox-host:<NAME>` through `image.build` (ASM-15).
  `stack.restart` re-creates the services. **Run containers keep the old image until their run
  ends**, so unlike A′ an image update ends no session.

## Assumption to prove

Row of [../../assumptions.md](../../assumptions.md).

- **ASM-35**, `doable` ([lab/035](../../../lab/035-root-unit-compose/README.md): systemd 257 as PID 1, Engine 29.10.2, Compose v5.8.1, a container restart as the reboot): root's unit brings the stack up at boot from root-owned files, and re-creating one service with `docker compose up -d --force-recreate <service>` leaves the broker-made run containers running and their networks in place (the re-created service's own reconnection to them is ASM-32).
