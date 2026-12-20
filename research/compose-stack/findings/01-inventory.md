**Feasibility:** no assumptions

# 1. What becomes a container

Code at commit e6cb91fc. Every row is **Fact** from the file named unless it says **Inference**.

## Long-lived host processes today

| Process | Started by | Where it is declared | Container in the user's design |
|---|---|---|---|
| sandbox service (the session daemon) | its systemd user unit | `src/services/sandbox/service.json`; SVC-02 | `sandbox` |
| agent service | its unit | `src/services/agent/` | `agent` |
| credentials service | its unit | `src/services/credentials/` | `credentials` |
| plugin data service | its unit | `src/services/plugin_data/` | `plugin-data` |
| credential proxy (its HTTP data plane in the daemon itself, `from services.credproxy.host import proxy`) | its unit | `src/services/credproxy/host/daemon.py:46` | `credproxy` |
| polling service | its unit | `src/services/poll/` | `poll` |
| delegation service = the orchestrator driver (one unit, `serve.sh`) | the orchestrator driver's unit | `drivers/orchestrator/driver.json`; ORC-76 | `delegation` (one container: the driver *is* the service) |
| web UI server | its unit (`drivers/web/serve.sh`), or `serve-oauth.py` with **oauth2-proxy** beside it | `drivers/web/serve-oauth.py:2-12`; WEB-15 | `web`, and `oauth2-proxy` as a container of its own |

The CLI (`run.sh`, `drivers/cli`) is started by the user in a terminal. It is not a daemon and stays
on the host as a thin client (as in A′, lab/020 confirmed ASM-20).

## Per-run and per-call processes today

| Process | Who starts it | Code | Lives | Container in the user's design |
|---|---|---|---|---|
| holder (one per session) | sandbox service, in a systemd scope | `src/services/sandbox/host/holder.py`; rule 17 | the session | the run's container |
| the run's own process (`runs.command()`): calls `open_run` on each service with **its own pid** (`os.getpid()`), builds the image, starts the agent container | the holder | `src/interfaces/driver/host/stages.py:175`, `credentials.py:97`, `plugin_data.py:47,80`, `delegation.py:113` | the run | the run's container |
| the run job (every `plugin.py` and `agent.py` hook of the run, one process) | sandbox service, as a job (SVC-41) | rule 35; ARCHITECTURE "How a run boots" | the run | the run's job container |
| mints of timed credentials, token providers | credentials service, a job per call | `plugins/token-auth/plugin.py:44,47,49`, `plugins/github/plugin.py` (`api.credential`) | seconds | see [04-processes](04-processes.md) |
| credproxy providers (`auth.provider`) | credproxy, a job per mint (30 s timeout) | `src/services/credproxy/host/daemon.py:223`; CPX-03..05 | seconds | see [04-processes](04-processes.md) |
| polling: a catalog, an action (a job each), a long-lived worker per source | polling service | POLL-10; `plugins/github/plugin.py` (sources, actions, `provide`) | seconds, or as long as the view is wanted | see [04-processes](04-processes.md) |

## Plugins that start processes or containers of their own

The task names candidates. A sweep of `plugins/*/plugin.py` and `plugins/*/host/` for `Popen`,
`subprocess`, `sandbox_docker`, `api.server` and `api.command` gives:

| Plugin | What it runs apart | Started by | Evidence | Verdict |
|---|---|---|---|---|
| **vs-code** | `host/vscode.py`, a long-lived **plugin server** of the web server (`api.server`), listening on a unix socket in a 0700 directory (`WEB_SOCKET`) that the web server relays to (WEB-116, WEB-143). It starts the **VS Code sibling container** through the broker (`sandbox_docker.connect()`) | the web server (`drivers/web/domain/plugins.py:373-380`: `mkdtemp`, then `Popen`) | `plugins/vs-code/plugin.py:18`; `host/vscode.py:4,111-116` | **separate process and container**: own container (the server), plus the sibling container it already has |
| **gcp-vm** | `host/broker.py`, one per run, a **child of the run job** (`Popen`), handed a listening socket from `run.pass_socket` (SBX-06, SEC-82) and the plugin's **token on an inherited descriptor** (`token_fd()`, SVC-32) | the run job | `plugins/gcp-vm/plugin.py:79,95-100`; VM-101 | **separate process**: own container per run |
| **dev-server** | the **demo container**, a sibling started in a thread of the run job through the sandbox service's `sandbox_docker("run", …)` op | the run job, through the sandbox service | `plugins/dev-server/plugin.py:128,157` | **already a container**. Only its networks change |
| **git-workspace** | `host/changes.py`, a **web server command** (`api.command`), one process per call. It runs `docker exec` into the run's container through the broker (`sandbox_docker.connect()`, SEC-12) | the web server | `plugins/git-workspace/plugin.py:28-29`; `host/changes.py:85-87` | **separate process**, short-lived: in a container that runs web plugin commands |
| **token-auth** | its kinds' `mint.py` (`subprocess.run`), inside a mint or provider job | a credentials job | `plugins/token-auth/plugin.py:228-235` | a subprocess of a job: **goes where the job goes**, not a container of its own |
| **upstream-proxy** | nothing of its own: its routes are served by the credential proxy (`run.credential_proxy_serve`), and UPX-07's "host proxy" is the credproxy daemon | the run job → credproxy | `plugins/upstream-proxy/plugin.py:47`; `src/services/credproxy/host/daemon.py:1-30` | **no separate process**: nothing to containerise beyond credproxy |
| **vpn** (AnyConnect) | `openconnect --authenticate`, a short subprocess of the run job; the tunnel itself runs **in the agent container** (`pass_feature("tun")`) | the run job | `plugins/vpn/anyconnect.py:50,132-144`; `plugins/vpn/plugin.py:46-60` | a subprocess: **stays in the run job's container**, which needs `openconnect` |
| ca-certs | `openssl x509`, a subprocess of the run job | the run job | `plugins/ca-certs/plugin.py:57` | a subprocess: stays in the run job's container |
| virtualization | nothing apart: asks `host.info` through the sandbox service | the run job | `plugins/virtualization/plugin.py:52` | none |

**Inference** (high confidence): the plugins that run *as separate processes or containers* of
their own are vs-code (server and sibling), gcp-vm (broker), dev-server (demo container) and
git-workspace (`changes.py`). upstream-proxy, vpn/anyconnect and token-auth only run subprocesses
of a job or of the run job, or nothing of their own. They move with their parent, not into
containers of their own. Two of these processes talk to the broker directly rather than through a
service (`vscode.py` and `changes.py` import `services.sandbox.host.docker`). In the user's
layering a plugin process reaches Docker only through a service op, so they would need
sandbox-service ops (see [../affected-ids.md](../affected-ids.md)).

## Plugin and agent code the drivers run today

The driver processes (the web server, the delegation service) run plugin and agent code too, as
subprocesses of their own. This code is not a separate service, but it **runs with the driver's
reach**: today it inherits the driver's environment and may call any service as the driver
(SVC-24). It is found by a sweep of `drivers/web/domain/` and `src/interfaces/driver/host/` for
`subprocess`:

| Code | Run by | Evidence |
|---|---|---|
| each plugin's **status command** (`api.on_status`), e.g. agent-status's `host/notify.py` | the web server, a subprocess per session event (`run_on_status`) | `plugins/agent-status/plugin.py:32`; `drivers/web/domain/plugins.py:138-166` |
| each plugin's **commands** (`api.command`) and **servers** (`api.server`) | the web server | above (vs-code, git-workspace) |
| an agent's **`signedIn`** and **`signIn`** commands (e.g. `claude auth status`, `claude auth login`, the latter kept running between two requests for the code) | the driver interface, in the driver's process | `src/interfaces/driver/host/agents.py:72-125`; `agents/claude/agent.json:9-10` |
| an agent's **`suggest`** and **`models`** commands (e.g. `host/routes.py --suggest`, `host/models.py`) | the driver interface | `agents.py:160-215`; `agents/claude/agent.json:11,20` |
| an agent's **`after_sign_in`** and **`forget_run`** hooks (`agent.py`, through `hooks.py` in a subprocess) | the driver interface | `agents.py:127-157,220-236` |

**Inference** (high): in the user's design, this code must not run in the `web` or `delegation`
containers. Those are on the services' driver networks, and plugin code there would have the
driver's reach (C5 in [03](03-identity.md)). It goes to the **`jobs` executor** as jobs without a
run (`plugin:<name>` or `agent:<name>`, the name claimed), which the drivers ask over the `runless`
network ([../design.md](../design.md#networks)). The `signIn` command lives between two requests,
so the executor must keep a job alive and hand it input later, as the polling service's long-lived
workers already need.

## Count

Static: 7 services (delegation included) + web + oauth2-proxy (optional) + a job executor for
plugin and agent code without a run (polling jobs, and the code the drivers run, above; see
[04-processes](04-processes.md)) + the vs-code server + a web plugin command runner = **11–12
containers per user**. Per run: the run's container, the run job's
container, the agent container, and as the run's plugins need them the gcp-vm broker, the demo
container and the VS Code container = **3–6 containers per run**.
