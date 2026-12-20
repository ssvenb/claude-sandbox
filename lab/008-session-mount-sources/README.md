---
tests: [ASM-08]
verdict: inconclusive
---

# 008: every mount source of a session, handed from the host-side container to the broker

## Assumption

> With `$HOME`, `/tmp` and `/run/claude-sandbox` mounted at their identical paths, the broker accepts every mount source the services hand it in a session (run sockets, state, the checkout for vs-code, agent homes, `auth.json`'s files, the plugin servers' socket dirs).

## Source

[ASM-08](../../research/assumptions.md), page
[docker-stack/findings/02-same-paths.md](../../research/docker-stack/findings/02-same-paths.md)
("What must be mounted at identical paths"). No wiki experiment ran it.

## Hypothesis

Each mount source the code hands the broker is under `$HOME`, `/tmp`, or the broker's read-only
exception `/usr/local/share/ca-certificates`. So a representative of each, made in the host-side
container as the services make it, is accepted, alone and all in one container. It fails if a
source of the sweep lies elsewhere, or is refused.

## Criteria

- **Confirmed**: the sweep below is complete (every place that hands a mount source to
  `sandbox.create`), **and** every source is accepted, which ideally a real session shows.
- **Refuted**: a source that a session always hands is refused even though `$HOME`, `/tmp` and
  `/run/claude-sandbox` are mounted at their identical paths.
- **Inconclusive**: every representative is accepted, but no real session ran, so the sweep's
  completeness rests on reading the code. Or a source is refused only in a layout that is not the
  default.

## Timebox

2 hours. Used: about 1 hour.

## Setup and versions

- Docker Engine 29.10.2 (runc, cgroup v2, cgroupfs driver), kernel 6.8.0-136-generic, on 2026-12-20.
- Image `python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`
  (Python 3.12.16), for the host-side container, the agent containers (retagged
  `claude-sandbox-lab008:latest` so that the broker takes it) and the root helper.
- The system under test: the repository's `src/broker/broker.py` and `sandbox_api.py` at commit
  `5bfd281b`, copied at run time into a root-owned `/usr/local/lib/claude-sandbox-lab008/` (0755,
  files 0644) and run as root with `python3 -I broker.py --user node`, as `install-host.sh` installs
  it; its socket `/run/claude-sandbox-lab008/broker.sock` (mode 0600, owned by `node`, in a 0755
  directory: the socket unit's `SocketMode=0600`, `SocketUser=`, `DirectoryMode=0755`) and its stage
  directory `/run/claude-sandbox-broker-lab008`. **Real binding** (no `--no-bind`): what Docker is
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
- A lab-only `HOME=/home/node/lab008-home` inside the host-side container, under the user's real
  home (the broker's root is the real `pw_dir`, `/home/node`). It keeps the experiment out of the
  sandbox's own `~/.local/state/claude-sandbox`. The paths below it have the shapes the code builds.
- This sandbox's checkout is `/workspace`, outside `$HOME`. A second checkout path is made under the
  lab HOME, at `~/claude-sandbox`, where README's quick start would put one.

## The sweep (code at commit 5bfd281b)

Searched: `pass_mount(`, `pass_socket(`, `pass_data_dir(`, `"mounts"`, `"source"`, and
`mount:ro|rw:` spec entries in `src/`, `plugins/`, `agents/` and `drivers/` (tests left out).
Every mount reaches the broker as `sandbox.create`'s `mounts`, built from the spec's
`mount:MODE:TARGET:SOURCE` entries (`src/orchestration/host/sandbox_docker.py:426-437`) or written
directly by a plugin.

| # | Source (what the code builds) | Root | Mode | Where |
|---|---|---|---|---|
| 1 | the sandbox service's `pass_socket` dir, `~/.local/state/claude-sandbox/sessions/runs/<run>/sockets/<n>` (gcp-vm's `vm.sock`) | `$HOME` | ro | `src/services/sandbox/host/daemon.py:507-524`; `plugins/gcp-vm/plugin.py:79` |
| 2 | the run's credentials dir, `~/.local/state/claude-sandbox/credentials/runs/<run>/credentials` | `$HOME` | ro | `src/services/credentials/host/daemon.py:131-136`; `src/interfaces/driver/host/credentials.py:104`; `src/interfaces/driver/host/runs.py:461` |
| 3 | the credproxy's per-run socket dir | `$HOME` (credproxy's state dir) | ro | `src/services/credproxy/host/serve.py:144` |
| 4 | the delegation service's run dir | `$HOME` (`wire.directory`, ORC-59) | ro | `src/services/delegation/host/serve.py:67` |
| 5 | the agent's home copy, `~/.local/state/claude-sandbox/agent/homes/<agent>/<run>` | `$HOME` | rw | `src/services/agent/host/daemon.py:170-172`; `agents/claude/agent.py:90`, `agents/copilot/agent.py:78`, `agents/deepseek/agent.py:45` |
| 6 | the workspace mirror, `~/.agent-workspaces/…` (also into dev-server's demo, VS Code, the mirror's clean-up container) | `$HOME` | rw | `src/interfaces/plugin/host/mirror.py:57,98`, `plugins.py:41`; `plugins/dev-server/plugin.py:130`; `plugins/vs-code/host/vscode.py:97` |
| 7 | the project's data dir, `${XDG_DATA_HOME:-~/.local/share}/claude-sandbox/data/<project>` | `$HOME` (unless XDG_DATA_HOME points elsewhere) | rw/ro | `src/services/sandbox/host/spec.py:197-205,359`; `plugins/data-mounts/plugin.py:23` |
| 8 | VS Code's store: `…/claude-sandbox/vscode/<run>/data`, `data/data`, `data/data/User`, `settings.json` | `$HOME` (XDG_DATA_HOME as 7) | rw, file ro | `plugins/vs-code/host/vscode.py:94-96,115` |
| 9 | the web UI's plugin server socket dir, `tempfile.mkdtemp(prefix="sandbox-<plugin>-<run>-")` | `/tmp` (`TMPDIR`) | rw | `drivers/web/domain/plugins.py:373`; `plugins/vs-code/host/vscode.py:98` |
| 10 | vs-code's own plugin directory, `<checkout>/plugins/vs-code/host` (`HERE`) | **the checkout** | ro | `plugins/vs-code/host/vscode.py:40,99` |
| 11 | the CA certificates, `CA_CERTS_DIR` or `/usr/local/share/ca-certificates` | the broker's `--allow-mount-ro` | ro | `plugins/ca-certs/plugin.py:14,22,43`; `src/broker/broker.py:533` |

**Not a mount source**: `auth.json`'s files (a GitHub App key, gcloud's config). The sweep finds no
`pass_mount` of them. The token providers and the gcp-vm broker **read** them in the host side
(`plugins/token-auth/github-app/mint.py`), so they need the `$HOME` mount of the host-side container,
not the broker. Image build contexts are no mount either: a tar streamed to `image.build` (ASM-15).

## How to run

```sh
./run.sh        # writes results/run.log
```

## Results

Raw log: [results/run.log](results/run.log). Each source alone (excerpt):

```text
[pass_socket] /home/node/lab008-home/.local/state/claude-sandbox/sessions/runs/lab008run/sockets/0 (ro)  -> result
[credentials] …/credentials/runs/lab008run/credentials (ro)                                              -> result
[credproxy] …/credproxy/runs/lab008run/sockets (ro)                                                       -> result
[delegation] …/delegation/runs/lab008run (ro)                                                             -> result
[agent_home] …/agent/homes/claude/lab008run (rw)                                                          -> result
[workspace_mirror] /home/node/lab008-home/.agent-workspaces/lab008-project/lab008run (rw)                 -> result
[data_dir] /home/node/lab008-home/.local/share/claude-sandbox/data/lab008-project (rw)                    -> result
[vscode_store_data], [vscode_store_data_data], [vscode_store_data_user] (rw), [vscode_settings_json] (ro)  -> result
[vscode_web_socket_dir] /tmp/sandbox-vs-code-lab008run-iamfxmri (rw)                                      -> result
[vscode_plugin_dir_checkout_under_home] /home/node/lab008-home/claude-sandbox/plugins/vs-code/host (ro)   -> result
[vscode_plugin_dir_checkout_elsewhere] /workspace/plugins/vs-code/host (ro)
    sandbox.create … -> {"error": "refused: mount source '/workspace/plugins/vs-code/host': outside the directories the broker mounts from (/home/node, /tmp, /var/tmp)", "refused": true}
[ca_certs] /usr/local/share/ca-certificates (ro)                                                          -> result
```

All 15 accepted sources in **one** container, started: each mount showed what the host-side
container had put there (`made-by` files, `vm.sock`, `route-0.sock`, `daemon.sock`, `web.sock`).

**Observations**

- 15 of the 16 representatives were accepted, alone and together, and their content was what the
  host-side container made.
- The one refusal: the checkout at `/workspace`, outside the user's home.
- `/usr/local/share/ca-certificates`, owned by root, was accepted through the broker's read-only
  exception.

**Inference**

- With `$HOME` and `/tmp` at their identical paths, every source of the sweep lies under a mount
  of the host-side container and under one of the broker's roots. The broker treats them exactly
  as it would a host process's.
- The checkout is the edge case. Under `$HOME` it is covered by the `$HOME` mount. Elsewhere
  (`/opt`, `/srv`, `/workspace`) the broker refuses vs-code's mount **today as well**, on a host
  with no container, because the path is outside its roots. A′ adds a second condition: the
  checkout must also be mounted at its own path into the host-side container, which a "mount all
  of `$HOME`" rule covers only when the checkout is under `$HOME`.
- `XDG_DATA_HOME` (rows 7 and 8) set to a path outside `$HOME` would fall outside both the mount and
  the broker's roots, today's behaviour for the broker included.

## Verdict

**Inconclusive.** Every representative of the swept sources is accepted, which supports the
assumption. Two things are missing for `confirmed`:

1. **No real session ran**, so the sweep's completeness rests on reading the code. A hook that
   builds a mount in a way the grep missed (a plugin's shell hook, a future plugin) would not show.
2. The checkout outside `$HOME` is refused. That is today's behaviour too, but it shows the
   assumption's "every source" holds only for checkouts under `$HOME`.

**What a person would run to decide it** on a real host with A′'s container: start a session with
the plugins that mount most (vs-code, dev-server, gcp-vm, credproxy routes, delegation, data-mounts,
ca-certs), and log every `sandbox.create`'s mount sources at the broker and their verdicts. For
example, wrap the broker's `Sources.open`:

```sh
sudo systemctl edit claude-sandbox-broker.service   # ExecStart= … with a logging copy of broker.py
journalctl -u claude-sandbox-broker -f | grep -E 'mount source|refused'
claude-sandbox --project <a project with vs-code, dev-server, gcp-vm, data-mounts, ca-certs on>
```

It is confirmed if no source is refused across a session, its VS Code and its demo, and the
checkout is under `$HOME`.

## Limits

- Nested sandbox (see Setup). Stand-in directories with the code's path shapes and modes, made by a
  stand-in script, not by the services themselves. Sub-paths (e.g. the credproxy's) follow the
  services' directory names (`SERVICE` constants), but are not proven to be exactly what each
  service makes.
- `XDG_STATE_HOME` and `XDG_DATA_HOME` were left unset.

## Implications for A′

Mounting `$HOME` and `/tmp` at their identical paths covers every mount source in the code, **if
the checkout is under `$HOME`**. Either install.sh requires that (it is where README puts it), or
root's unit mounts the checkout at its own path too. The broker's roots would then still refuse it
outside `$HOME`, as today. `auth.json`'s files need the `$HOME` mount, not the broker.
