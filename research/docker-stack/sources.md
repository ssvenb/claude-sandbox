**Feasibility:** no assumptions

# Sources

All accessed 2026-12-20. Repository files are cited at commit 075e1c18 on the pages themselves.

## Primary documentation

| Source | Used for |
|---|---|
| Docker, "Isolate containers with a user namespace" — https://docs.docker.com/engine/security/userns-remap/ | uid mapping, daemon-wide, incompatible with `--pid=host` / `--network=host`, `--userns=host` per container |
| Docker, "Rootless mode" — https://docs.docker.com/engine/security/rootless/ | socket under `/run/user/<uid>`, subuid requirement |
| Docker, "Rootless mode: troubleshooting" — https://docs.docker.com/engine/security/rootless/troubleshoot/ | `--net=host` namespaced inside RootlessKit until Engine v29.5 |
| Docker, "Host network driver" — https://docs.docker.com/engine/network/drivers/host/ | shares the host's network namespace; `-p` ignored; Linux Engine support |
| Docker, `docker container run` reference — https://docs.docker.com/reference/cli/docker/container/run/ | `--pid container:<name>` / `host`; `--userns host`; containers with `--network=host` keep their own UTS namespace |
| Docker, Compose container spec — https://docs.docker.com/reference/compose-file/container-spec/ | `network_mode: host` / `service:`, `pid` "platform specific", `userns_mode`, `init`, `user` |
| Docker, Compose services — https://docs.docker.com/reference/compose-file/services/ | `restart` policies |
| unix(7) — https://man7.org/linux/man-pages/man7/unix.7.html | SO_PEERCRED captured at connect(2); socket permissions; SCM_RIGHTS |
| user_namespaces(7) — https://man7.org/linux/man-pages/man7/user_namespaces.7.html | credentials over unix sockets translated into the receiver's mappings; overflow uid 65534 |
| systemd, "Container Interface" — https://systemd.io/CONTAINER_INTERFACE/ | what systemd as PID 1 needs (cgroup delegation, CAP_SYS_ADMIN, logind) |
| Sysbox security guide — https://github.com/nestybox/sysbox/blob/master/docs/user-guide/security.md | Sysbox always uses the user namespace |
| Karpathy, "LLM Wiki" — https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f | the wiki's structure ([../SCHEMA.md](../SCHEMA.md)) |

## Project data (GitHub API, `gh api repos/<repo>` and `/releases/latest`)

| Repository | Latest release | Last push | Open issues | Licence |
|---|---|---|---|---|
| docker/compose | v5.8.1 (2026-11-27) | 2026-12-18 | 81 | Apache-2.0 |
| moby/moby | docker-v29.10.2 (2026-12-10) | 2026-12-18 | 4026 | Apache-2.0 |
| just-containers/s6-overlay | v3.2.3.2 (2026-07-16) | 2026-11-07 | 9 | ISC (COPYING) |
| Supervisor/supervisor | tag 4.3.0 (no GitHub release); last commit 2025-12-21 | 2025-12-21 | 188 | BSD-style (LICENSES.txt) |
| nestybox/sysbox | v0.7.2 (2026-11-23) | 2026-12-20 | 226 | Apache-2.0 |
| rootless-containers/rootlesskit | v3.4.0 (2026-12-02) | 2026-12-14 | 55 | Apache-2.0 |

## Experiments (raw data)

[E1](experiments/e1-peercred.md), [E2](experiments/e2-broker-paths.md),
[E3](experiments/e3-loopback.md), [E4](experiments/e4-no-systemd.md),
[E5](experiments/e5-hostname.md), [E6](experiments/e6-holder-survives.md). They ran on Docker
Engine 29.10.2, cgroup v2, kernel 6.8, inside this session's sandbox, which is itself a
user-namespaced container with its own dockerd. **Limit**: no experiment ran the broker as root
with real staged binds (`--no-bind` test mode: the same checks, but docker gets the checked
path). The `O_NOFOLLOW` open and the stage bind happen in the host's mount namespace either way,
so the result transfers (inference, high confidence). systemd-in-Docker (option A) was not tried.
