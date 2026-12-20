**Feasibility:** open

# 2. Same paths inside and outside, and handoffs across a boundary

Code at commit 075e1c18.

## The claim checked

The claim: "The broker bind-mounts host paths by name, only those under the user's home, /tmp,
/var/tmp or /run/user/<uid> that the user owns, with no symlinks."

**Confirmed.** `Sources.open` (`src/broker/broker.py:116-132`) normalises the path, opens it
component by component with `O_NOFOLLOW` (`:77-99`), requires `st_uid == caller` and a directory,
file or socket, and refuses anything outside the roots `[pw_dir, /tmp, /var/tmp, /run/user/<uid>,
--allow-root…]` (`:538`). `/usr/local/share/ca-certificates` is the read-only exception
(`--allow-mount-ro`, `:534`). The broker resolves every path **in the host's mount namespace**.

**Fact** ([E2](../experiments/e2-broker-paths.md)), against the real broker in its test mode:

- (a) A directory that a services container made at the same path as on the host is mounted into
  an agent container, and its file is read there.
- (b) A path that exists only inside the services container is refused: "No such file or directory".
- (c) The same directory, named by a different in-container path (`/state/run2`), is refused:
  "outside the directories the broker mounts from".
- (d) A unix socket that a process in the services container listens on, mounted into an agent
  container, is connected to from there. This is the pattern of run sockets, credproxy and
  delegation sockets.

**Inference**: case (c) is the benign failure. The dangerous one: if a host directory is mounted
at a *different* path that also exists on the host under the allowed roots, the broker silently
mounts the **host's** directory of that name, not the one the service wrote. **Every path the
services hand the broker must therefore be mounted at the identical path, read-write where the
services write.** Confidence: high.

## What must be mounted at identical paths

| Path | Why | Mode | Source |
|---|---|---|---|
| `$HOME/.local/state/claude-sandbox/` | every service's state dir, daemon sockets, `service.key`, run dirs and run sockets (`/run/credentials`, `/run/credential-proxy`, `/run/delegation`, `pass_socket`'s dirs), sessions and holders | rw | INST-141, SVC-10, SVC-39, SVC-40, SBX-06, CRED-01, CPX-01; ARCHITECTURE "Who writes it" table |
| `${XDG_STATE_HOME}/claude-sandbox` where set | the polling service, agents' homes and the build lock still follow XDG_STATE_HOME | rw | README release note #381 |
| `${XDG_DATA_HOME:-~/.local/share}/claude-sandbox/` | project data dirs (SBX-09), vs-code's per-run data dir (DATA-10, SVC-50) | rw | `src/services/sandbox/host/spec.py:68-70`; `plugins/vs-code/host/vscode.py:83-100` |
| `~/.config/claude-sandbox/` (`$SANDBOX_SETTINGS_DIR`) | settings, projects, roles, `auth.json`, the environment file; the web UI edits them | rw | SET-31, INST-88 |
| `~/.agent-workspaces/` | workspace mirrors (`workspace_mirror`), mounted into runs and the VS Code container | rw | MIR-01, MIR-03; `src/interfaces/plugin/host/plugins.py:41` |
| the checkout (e.g. `~/claude-sandbox`) | vs-code mounts its own plugin directory into its container (`{"source": str(HERE), "target": "/opt/vscode"}`); the image build context; the web UI's `git pull` (WEB-64) | rw | `plugins/vs-code/host/vscode.py:99` |
| `~/.claude`, `~/.claude.json`, `~/.copilot` | agent home copies are read from them (`on_home`); sign-in and the credproxy provider write the user's login (AGS-08, WEB-72) | rw | AGS-03, AGS-08, SET-07, SET-08 |
| `~/.config/gcloud`, the files `auth.json` names (e.g. a GitHub App key at any path) | token providers and the gcp-vm broker read them | ro | TOK-28, AUTH-04; `plugins/token-auth/github-app/mint.py:76` |
| `/tmp` (or a `TMPDIR` under a mounted path) | the web server's plugin servers make their sockets with `tempfile.mkdtemp()`, and vs-code mounts that dir into its container | rw | `drivers/web/domain/plugins.py:373`; `vscode.py:85,98` |
| `/usr/local/share/ca-certificates` | ca-certs reads it (`openssl x509`), and the broker mounts it read-only | ro | `plugins/ca-certs/plugin.py:14,43,57` |
| `/run/claude-sandbox/` (the broker's socket dir) | layer 2's `BrokerDocker` | rw for connect | `src/orchestration/host/sandbox_docker.py:45` |
| `/dev/net/tun`, `/dev/kvm` | only *stat*ed by the vpn and virtualization plugins to decide (VPN-06, VIRT-05); a container sees its own `/dev` | ro bind, or ask the broker | `plugins/vpn/plugin.py:18,49`; `plugins/virtualization/plugin.py:10,36` |

**Inference**: the `auth.json` row makes a closed list brittle, because a user may point a secret
at any path under `$HOME`. **The simplest correct mount is all of `$HOME` at `$HOME`.** That gives
no isolation from the user's home, which is no loss compared with today, where the same code runs
as the user on the host. A narrower list (with `auth.json`'s paths checked at start) is possible
but brittle. This is open decision D3 in [decisions.md](../decisions.md).

`HOME`, the uid and gid, and `XDG_*` must be the same inside, because paths are built from them
(`wire.py:38,71`, `scopes.py:58`).

Missing from the first read: **the checkout path** (vs-code), **`/tmp`** (plugin servers'
sockets), the **agent homes** and the **`auth.json` files**.

## Handoffs across a boundary

| Handoff | What crosses | A′ (one container) | B (container per service) |
|---|---|---|---|
| `pass_socket` (SBX-06): the sandbox service hands the run job a listening socket's descriptor | SCM_RIGHTS over the sandbox daemon's socket (`wire.py:12-14`, `:114-144`) | same container | crosses containers. **Works**: SCM_RIGHTS passes an open file description over any unix socket both can reach, whatever their mount namespaces (unix(7)) |
| `open_run`'s stdout and stderr (the run hands its output to the sandbox service) | SCM_RIGHTS, as above | same | works, as above |
| `token_fd()` (the gcp-vm broker's token) | an inherited descriptor from the run job to its child (`plugins/gcp-vm/plugin.py:100`, `pass_fds`) | same | same: parent and child are in the runner |
| gcp-vm broker's socket | from `pass_socket`, inherited | same | same |
| <a id="pids"></a>**`open_run`'s pid** (SVC-34: the run's state goes when its process dies; SVC-37: taken back on restart) | **a pid as a JSON number**, checked as `/proc/<pid>/stat` (`server/__init__.py:164-173`, `:319`) | same PID namespace: works | **breaks** unless all containers share one PID namespace. Fact ([E1](../experiments/e1-peercred.md)): a process that is pid 1 in its container is pid 6801 to the host; the kernel translates SO_PEERCRED's pid, never a number in JSON |
| run.sh's terminal | a session attach over the sandbox daemon's socket (bytes, not fds) | works from a host client | works |

Missing from the first read: the **pid in `open_run`**, which is what makes B need a shared PID
namespace (`pid: service:<one>` or `pid: host` for every service). Compose's spec says only that
`pid` values are "platform specific" (compose container spec, accessed 2026-12-20). Docker's run
reference documents `container:<name|id>` ("joins another container's PID namespace") and `host`.

## Assumptions to prove

Each is a row of [assumptions.md](../../assumptions.md), with the full wording there. E1–E6 ran in this research's nested sandbox (Docker inside a user namespace), not on a real host and not as `lab/` experiments, so they did not decide the rows. The `lab/` experiments of 2026-12-20 did (ORC-263); their verdicts are in [assumptions.md](../../assumptions.md) and folded in on [lab-verdicts](../lab-verdicts.md).

- **ASM-04**: the broker accepts a mount source made inside the host-side container under a same-path mount, and refuses a container-only path or a different in-container path. [E2](../experiments/e2-broker-paths.md) (a), (b) and (c) already settle it, against the real broker in its test mode. **Lab verdict:** confirmed → doable, [lab/004-broker-same-path](../../../lab/004-broker-same-path/README.md) (2026-12-20).
- **ASM-05**: a unix socket served in the host-side container is reachable from an agent container the broker mounts it into. [E2](../experiments/e2-broker-paths.md) (d) already settles it. **Lab verdict:** confirmed → doable, [lab/005-socket-into-agent](../../../lab/005-socket-into-agent/README.md) (2026-12-20).
- **ASM-06**: an FD handoff (SCM_RIGHTS) crosses containers. No experiment here: the claim rests on unix(7). It matters for option B only. **Lab verdict:** confirmed → doable, [lab/006-scm-rights](../../../lab/006-scm-rights/README.md) (2026-12-20).
- **ASM-07**: a pid as a JSON number does not cross PID namespaces, and does cross a shared one. [E1](../experiments/e1-peercred.md) shows only that a container's pids differ from the host's (pid 1 inside, 6801 outside). Neither half was run between two containers. **Lab verdict:** confirmed → doable, [lab/007-pid-json](../../../lab/007-pid-json/README.md) (2026-12-20).
- **ASM-08**: mounting `$HOME`, `/tmp` and `/run/claude-sandbox` at their identical paths covers every mount source of a session. Not tested: the table above comes from reading the code. **Lab verdict:** inconclusive, [lab/008-session-mount-sources](../../../lab/008-session-mount-sources/README.md) (2026-12-20).
