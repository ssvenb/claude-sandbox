**Feasibility:** doable

# 6. Host programs, and what the services image must contain

Code at commit 075e1c18. From a sweep of every `subprocess`, `os.exec*`, `shutil.which` and
`Popen` in host-side code (src/, drivers/, plugins/*/plugin.py and host/, agents/*/agent.py and
host/), with spot checks.

## Corrections to the first read

The list "git, gh, ssh, netbird, openconnect, code, node/npm, uv, docker, systemctl, loginctl"
is **not accurate**:

| Program | Run by host code? | Evidence |
|---|---|---|
| `gh` | **no**: GitHub is reached over HTTP from Python (`requests`, `urllib`); `gh` runs in the agent container | WEB-07 ("shall not need `gh`") |
| `netbird` | **no**: the vpn plugin mints a setup key through NetBird's HTTP API; the binary runs in the container | `plugins/vpn/netbird.py` |
| `openconnect` | **yes**: the AnyConnect login (`openconnect --authenticate`) runs on the host | `plugins/vpn/anyconnect.py:50`; AC-17 |
| `code` | **no**: it runs in the VS Code sibling container (`vscode.py --serve`) | `plugins/vs-code/host/vscode.py:105` |
| `node`, `npm` | only at **install** time (the web build, `drivers/web/setup.sh`), and as the runtime of the `claude` CLI | WEB-212, WEB-243 |
| `docker` | only for **LocalDocker** (no broker); with the broker, none | `src/orchestration/host/sandbox_docker.py:50-58,161-186` |
| `git` | yes: the version line (LOG-20) and the web UI's `git pull` (WEB-64); git-workspace's host side goes through `docker exec` | `src/services/interface/server/__init__.py:180`; `drivers/web/domain/system.py:30`; `plugins/git-workspace/host/changes.py:31` |
| `systemctl`, `systemd-run`, `loginctl` | yes; they go away in a container ([problem 1](01-systemd.md)) | `jobs.py`, `sessions.py`, `system.py`, `installer.py` |
| `ssh` | yes: the gcp-vm broker's own login to its VM (its own key and known_hosts, not `~/.ssh`) | `plugins/gcp-vm/host/broker.py:756-761` |
| `uv` | yes: `run.sh`, `serve.sh` (`uv sync` when the venv is missing) | `run.sh`; WEB-08, WEB-245 |

**Missing from the first read**: `openssl` (ca-certs: `plugins/ca-certs/plugin.py:57`), `jq`
(`src/interfaces/plugin/host/api.py:576`, `src/services/poll/host/compose.py:82`,
`plugins/upstream-proxy/plugin.py:53`, required by `runs.py:340`), `hostname`
(`drivers/web/main.py:63`), **`oauth2-proxy`** (`drivers/web/serve-oauth.py:86,109`), **the
`claude` CLI** (`src/interfaces/driver/host/agents.py:77,92`: `claude auth status`, and
`claude auth login` with `BROWSER=true` for the dashboard's sign-in), and the manifest-named
scripts (plugins' status commands, token-auth's `mint.py`, agents' `suggest` and `models`), which
need Python and the venv.

## The services image must contain

- Python 3 matching `pyproject.toml`, `uv`, and the locked environment (`uv.lock`). Build it
  **inside the image** or at a container-only path (`UV_PROJECT_ENVIRONMENT`). A `.venv` in the
  shared checkout would hold interpreter paths valid on one side only, so host and container must
  not share it (inference, high confidence).
- `git`, `jq`, `openssl`, `openssh-client`, `openconnect`, `hostname` (inetutils or busybox) and
  `ca-certificates`. `ps` is not needed: the code reads `/proc` itself.
- `oauth2-proxy` (pinned, checksummed as SEC-78 does for Node).
- Node 20.19+ and the `claude` CLI, for the dashboard's sign-in (WEB-72). Otherwise sign-in
  stays a host step, and the user runs `claude auth login` themselves.
- The web UI's built pages: build them in the image, or keep building them into the mounted
  checkout with `setup.sh`.
- **Not** `docker` (the broker is reached over its socket by layer 2's own client), **not**
  systemd, **not** `gh`, `netbird` or `code`.
- An `/etc/passwd` entry for the user's uid ([problem 3](03-uid-broker.md)).

**Fact** ([lab/021](../../../lab/021-host-image/README.md)): the image is about **1.2 GB**, not the ~300–500 MB first inferred, and needs `/usr/sbin` on its `PATH` and the passwd entry built in. It is
rebuilt only when `uv.lock`, the Node version or the tool pins change, not on every code update,
because the code is mounted (see [options.md](../options.md)).

## Host prerequisites afterwards

The host needs only Docker (rootful), systemd (for the broker's socket and root's unit), and
python3 for the broker (`python3 -I`, standard library), plus Sysbox where wanted. uv, Node,
openconnect, oauth2-proxy, the claude CLI, a **user** systemd manager and **lingering** are no
longer the host's. INST-08 shrinks accordingly. This is the main practical gain of the move.

## Assumptions to prove

Each is a row of [assumptions.md](../../assumptions.md), with the full wording there. E1–E6 ran in this research's nested sandbox (Docker inside a user namespace), not on a real host and not as `lab/` experiments, so they did not decide the rows. The `lab/` experiments of 2026-12-20 did (ORC-263); their verdicts are in [assumptions.md](../../assumptions.md) and folded in on [lab-verdicts](../lab-verdicts.md).

- **ASM-21**: the services image can hold every host program listed, each starting as the user's uid. Not tested. **Lab verdict:** confirmed → doable, [lab/021-host-image](../../../lab/021-host-image/README.md) (2026-12-20).
- **ASM-22**: a container-only venv keeps the shared checkout usable from both sides, where a shared `.venv` would not. Not tested: inference. **Lab verdict:** confirmed → doable, [lab/022-container-venv](../../../lab/022-container-venv/README.md) (2026-12-20).
