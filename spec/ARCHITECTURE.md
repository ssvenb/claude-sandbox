# Architecture of claude-sandbox

How the sandbox is built. What it must do is in [REQUIREMENTS.md](REQUIREMENTS.md); how to start, in [README.md](../README.md).
[tests/unit/test_architecture.py](../tests/unit/test_architecture.py) and [tests/unit/test_manifests.py](../tests/unit/test_manifests.py) hold the code to these rules.

## Rules

**Core and extensions**
1. **The core is plugin-agnostic** (`src/`, `drivers/`, `agents/`, `run.sh`, `Dockerfile`, `web/`). It starts a run with no plugin at all, and reads, runs or names nothing of a plugin's.
2. **Plugins are independent of each other.** They share only core mechanisms; `priority` orders stages but is not a dependency, so a manifest has no `requires`, `provides` or `conflicts`.
3. **Adding a plugin, agent or driver changes nothing in the kernel** (`plugins/<name>/`, `agents/<name>/`, `drivers/<name>/`). The kernel changes only for a mechanism every plugin or agent may use.
4. **The core and the installers are driver-agnostic** (`src/`, `install.sh`, `install-host.sh`). They install what each `driver.json` declares, in one place for all drivers.
5. **What several plugins need belongs to the core.** The core can provide shared variables to every stage when several plugins use them; it declares them itself (`src/interfaces/driver/host/kernel.json`, `STAGE_ENV` in `tests/unit/test_architecture.py`).
6. **Plugins and agents do not talk through variables.** Each reads only its own variables, the core's, and the machine's.

**Layers** (see [Layers](#layers))

7. **A layer uses only the one below it, without exception.** Layer 5 reaches a service through layer 4's service client; layer 3 alone uses layer 2, and layer 2 alone layer 1. `tests/unit/test_architecture.py` checks it (SVC-68).
8. **Components of one layer do not use each other.** No service calls another (SVC-01). Two layers have a base, which is no component of them: layer 3 the service interface's server half and wire (`src/services/interface`), which every service is built on; layer 4 the service client (`src/interfaces/service`), which the plugin and the agent interface are built on and through which a plugin, an agent and the driver interface reach any service.
9. **The sandbox service's ops are told apart by their callers.** Its run helpers (`pass_*`, `pass_socket`, `sibling_pass`, `workspace_mirror`, `runtime`, `register_container`, …) are for a run's plugins and agent; its sessions and runs (`open_run`, start, attach, stop, …) are the driver interface's alone (each op declares its callers, SVC-27).
10. **A plugin or an agent uses its interface and what that may use; a driver uses the driver interface alone.**
11. **`src/common` is beside the layers.** Every layer may use it; it uses nothing.
12. **Host and container sides are apart** (`host/`, `container/`). The image copies only `container/`.
13. **A driver reads no manifest and runs no hook itself.** It asks the driver interface (`catalog.py`, `agents.py`).
14. **New code goes where its kind lives** ([table](#where-new-code-goes)).

"Uses" means an import, a path into another component, a call of its shell function, or a read of its variable. A comment may name anything.

**Host processes and sessions**

15. **All host services (the web server and every service daemon) take their environment from one file** (`~/.config/claude-sandbox/environment`). A missing, linked or foreign-owned file stops the service; systemd never reads it.
16. **A session's conversation lives in the sandbox service** (the session daemon); drivers keep none of it.
17. **A session's process belongs to its holder, a run's hooks to its run job**, each in a systemd scope of its own, so a service daemon's restart or crash ends no session and no run (SVC-38).
18. **One run, one session.**
19. **Stopping belongs to the daemon**, through `sandbox.py`.
20. **The session daemon is agent-agnostic.** It knows only the events in `chat-wire.mjs`.

**Plugins and agents**

21. **A plugin's host side is `plugin.py` alone, an agent's `agent.py` alone.** A plugin with `host.sh` or `web.sh`, or an agent with `home.sh`, `host.sh`, `after-sign-in.sh` or `forget-run.sh`, is refused.
22. **What a plugin has for the agent goes through the agent service** (`src/services/agent`).
23. **Long-lived credentials never enter the container.** Short-lived tokens are minted on the host and mounted read-only (`/run/credentials`); the credentials service alone writes them, a plugin puts, removes or declares them. The one deliberate exception is the vpn plugin's AnyConnect session cookie, which the server may keep valid beyond 24 hours (SEC-79); the login it comes from stays on the host.
24. **A plugin gets another's tokens only through the token interface**, which names neither plugin; with no provider it goes on without.
25. **Plugin files are root-owned and read-only in the image** (`/opt/plugins`; `bin/` 555, the rest 444). They are guardrails, not a boundary.
26. **Never set an agent's `userEmail` to an address you don't control.**

**Services**

27. **The polling service is the one place a project's sources run** (`src/services/poll`). It knows no plugin.
28. **The broker takes typed operations, never a `docker` command line** (`src/broker`). Its one client is the runtime port's Docker adapter (layer 2).
29. **Secrets never appear on a command line.** Container env goes in the API body or on stdin.
30. **The web server has its own three layers** (`drivers/web`: `api/` → `domain/` → `infra/`). Modules are referenced by module name, and `async` stays at the edge.
31. **Container scripts use the standard library only.** Host code runs in the uv environment (`pyproject.toml`, `uv.lock`).
32. **The host is Python; only the installation is bash.** `install.sh`, `install-host.sh` and what they run (a driver's `setup.sh`, `configure-build-cache.sh`) are bash; the launchers `run.sh`, `drivers/web/serve.sh` and `drivers/orchestrator/serve.sh` are POSIX `sh` that start Python; nothing else on the host is a shell script. The container side may be either.

**The services** (see [The service interface](#the-service-interface))

33. **Every service is one systemd daemon per user on the service interface** (`src/services/<name>/`, its user unit in `service.json`): one wire, one set of error kinds, callers named by token, runs opened and closed by the driver interface. No gateway stands in front of them, and none runs without systemd.
34. **A service alone writes what it keeps.** Its state is in a namespace of its own of the [storage port](#the-storage-port), which no other service opens; its working files (sockets, what it has mounted into containers) are in its directory (`$HOME/.local/state/claude-sandbox/<dir>`). Everyone else asks it through the service client: the runs' records the sandbox service, a run's credentials the credentials service, the web UI's items and a plugin's private state the plugin data service, an agent's home copies and the user's agent login the agent service. One named exception, to revisit later: the vs-code plugin writes its per-run data directory (`~/.local/share/claude-sandbox/vscode/<RUN_ID>`, its `settings.json`) itself, the VS Code sibling container's read-write working directory (DATA-10, SVC-50). `tests/unit/test_architecture.py` checks it (SVC-51): a guardrail, like rule 25, not OS isolation.
35. **Plugin and agent code runs in a service only as a job process**: one process per call (a run's hooks: one per run; a polling source's calls: one long-lived job worker per source, its calls one at a time), in a session of its own, killed at its timeout, with the command layer 5 names. A service still knows no plugin.

**The runtime** (see [The runtime port](#the-runtime-port))

36. **The runtime port's terms name no product.** Docker is known to its Docker adapter and the broker alone (RTM-01, RTM-06). A term that cannot be neutral yet is [listed](#not-neutral-yet), with the stage that removes it.
37. **A container a plugin starts beside the sandbox is tied to its run's session** (`register_container`). The sandbox service removes it once the session ends (SBX-13, SBX-14); the plugin has no removal of its own.

**The storage** (see [The storage port](#the-storage-port))

38. **A service reaches its state through the storage port alone, and assumes no local directory for it.** What is no state (sockets, trees mounted into containers, short-lived credentials, the user's settings) [stays out of the port](#what-stays-out-of-the-port), and each such file is listed there with the stage that takes it (STO-01, STO-14).
39. **The storage port's terms name no file system.** Paths, modes, renames and locks are known to its file backend alone (layer 1); an item is named by its collection and its key.
40. **A driver and the driver interface keep no state of their own on the host.** What they keep is a record of the sandbox service (SBX-17), its content theirs to understand.

## Layers

```
 implementations (outside the layers), each on layer 5 alone:
   drivers/cli: run.sh, the launcher  ·  drivers/web: its own api/ → domain/ → infra/
   drivers/orchestrator: what the orchestrators' tools do, and the events' triggers
                               │ a driver uses L5 only
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L5  DRIVER INTERFACE        src/interfaces/driver/{host,container}                 composition root           ║
 ║     config: system · groups · roles · projects · scopes → resolved settings                                   ║
 ║     (auth.json in the same settings directory: its secrets read by the token providers and the proxy)         ║
 ║     which plugins and which agent run  →  their stages, in order  →  a run's sandbox                          ║
 ║     runs: start · resume · remove · the same as a process of its own                                          ║
 ║     a run's record: branch, target, project, role, parent (kept by the sandbox service); kept, marked deleted,║
 ║     while an open item is listed on its branch or a child is kept · sweep_deleted_runs (--sweep-runs)         ║
 ║     runs: open_run · close_run · forget_run on every service, through layer 4's service client                ║
 ║     the job commands the services run: run job · mint · provider · catalog · source · action                  ║
 ╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
                               │ ONLY L4: it loads the plugins and the agent, and calls the service client
                               ▼
 ╔══════════════════════════════════════════════════════╗ ╔══════════════════════════════════════════════════════╗
 ║ L4  PLUGIN INTERFACE   src/interfaces/plugin/        ║ ║ L4  AGENT INTERFACE   src/interfaces/agent/          ║
 ║   plugin.json · plugin.py: register(api)             ║ ║   agent.json · agent.py: register(api)               ║
 ║   (host hooks · sources · actions · map ·            ║ ║   host/ · container/: shell, the chat bridge         ║
 ║   declarations) · container/: shell                  ║ ║                                                      ║
 ║   written against it: plugins/*                      ║ ║   written against it: agents/*                       ║
 ╚══════════════════════════════════════════════════════╝ ╚══════════════════════════════════════════════════════╝
                               │ both are built on
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L4  SERVICE CLIENT          src/interfaces/service/{host,container}   the base of layer 4, no component of it ║
 ║     the service interface's client half (standard library only) and each service's typed wrappers on it:      ║
 ║     the one way to a service for the driver interface, a run's hooks, a job, a plugin's own process and       ║
 ║     the container side · a run's helpers (pass_* · runtime · register_container · put_credential · …)         ║
 ╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
                               │ the wire, as the driver, plugin:<n>@<run>, agent:<n>@<run>, plugin:<n> or container@<run>
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L3  SERVICES      src/services/<name>/{host,container}/ · one daemon per user each, a systemd user unit       ║
 ║                   (service.json) · no service calls another · no gateway in front of them                     ║
 ║                                                                                                               ║
 ║   service interface   src/services/interface/{server,wire.py}   the base of layer 3, not a service            ║
 ║     server/  socket (0700, the user's own) · lifecycle · hello · ping · typed and stream ops with             ║
 ║              validated args · one set of error kinds · callers by token, each op declaring its callers ·      ║
 ║              open_run / close_run / forget_run (a run's state gone when its process dies) · its state in a    ║
 ║              namespace (L2) · a run's read-only dir or run socket for its container · the job runner          ║
 ║     wire     {"v":1,"op","args","token"} → {"ok"} | {"error":{kind,message}}; streams: {"ok":snapshot},       ║
 ║              {"event"}…, {"end":true}; hello first; JSON alone, language-neutral                              ║
 ║                                                                                                               ║
 ║   sandbox       (the session daemon) every session and its conversation · a run's host stage: its hooks as    ║
 ║                 the run's job · pass_* · pass_socket · runtime · containers tied to a session · the           ║
 ║                 container program: a run's image and container · the runs' records, for the driver interface  ║
 ║   agent         plugins say, the agent gets (auth provided, home handed) · per-run home copies · the user's   ║
 ║                 agent login file (AGS-08)                                                                     ║
 ║   credentials   put · remove · timed mints as jobs · token providers as jobs, cached · /run/credentials (ro)  ║
 ║   plugin data   the web UI's items · a plugin's private state (keys, known hosts, pids, logs, caches), per    ║
 ║                 run or per plugin                                                                             ║
 ║   credproxy     serve(routes) · stop: a route set per run; its data plane stays HTTP; providers as jobs       ║
 ║   delegation    the orchestrator runs' sockets · a request's shape checked, handed to the orchestrator        ║
 ║                 driver, answered with its answer                                                              ║
 ║   poll          views: get · subscribe · want · refresh · action; a job worker per source                     ║
 ╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
                               │ ONLY L3 uses L2
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L2  RUNTIME PORT            src/orchestration/{host,container}/                                               ║
 ║     host/       runtime.py: the port, workloads and images in neutral terms → docker.py: its Docker adapter · ║
 ║                 image.py: an image's tag, whether it needs building, one build at a time                      ║
 ║     container/  entrypoint (as root) → setpriv → agent-setup (as node): two places to run                     ║
 ║                 a script during the boot, which the image fills                                               ║
 ╟───────────────────────────────────────────────────────────────────────────────────────────────────────────────╢
 ║ L2  STORAGE PORT            src/orchestration/host/storage.py   apart from the runtime port                   ║
 ║     a namespace per service: records · logs · blobs, in neutral terms → its one backend, files                ║
 ╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
                               │ ONLY L2 talks to L1
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L1  BACKENDS     Docker, the one runtime backend: src/broker/   root · socket-activated · typed               ║
 ║                  {"v":1,"op":…} API                                                                           ║
 ║              Files, the one storage backend: src/storage/   in the process that asks · where each item lies,  ║
 ║                  its mode, its replacement in one step                                                        ║
 ╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
                 ▼                                             ▼
           Docker daemon              $HOME/.local/state/claude-sandbox (stage 5: a volume)

 beside the layers:  src/common   host/: where the checkout is · a refusal (Die) · a line said (say)
                                  · a warning (warn) · the diagnostics logger (get_logger)
                                  container/: output.sh, warn and die for the container's shell
                                  every layer may use it; it uses nothing
```

What a service and its callers both need (the wire, a contract, names, limits) belongs to the service, in
layer 3; the service client imports it from there, and no service imports the client. What runs in a
caller's process (a wrapper, a hook's helper, a provider's `core`, the exit hooks a run's job keeps) is
layer 4's or above. A service reaches code of a higher layer only as a command it is given (rule 35), and
a caller code of a service only over the wire, or as a command the service answers (the container program,
SBX-10).

### Where new code goes

| New code | Goes in |
|----------|---------|
| something every driver needs from a held run | the sandbox service's sessions + the driver interface's `sessions` |
| a new operation on containers or images, or a field of one | the runtime port (`src/orchestration/host/runtime.py`), in neutral terms; its Docker side in the Docker adapter beside it, and in the broker |
| another runtime backend (Kubernetes) | an adapter beside the Docker one in layer 2, and what it needs on the host in layer 1; no caller changes |
| something a service keeps | a collection of its namespace, of the shape that fits: a record, a log or a blob ([the storage port](#the-storage-port)); never a file it opens itself |
| a new operation on kept state | the storage port (`src/orchestration/host/storage.py`), in neutral terms, its guarantee and its case in the contract test (STO-13); its file side in the file backend |
| another storage backend (a database, an object store) | a module beside the file backend in layer 1 (`src/storage/`), held to the contract test; no caller changes |
| something a driver or the driver interface keeps | a record of the sandbox service (SBX-17), through the service client |
| a file or a socket a container is handed | the service's directory, as a working file, listed under [What stays out of the port](#what-stays-out-of-the-port) |
| something a plugin needs of its run's sandbox (a new `pass_*`) | an op of the sandbox service, for a run's plugins and agent |
| something a plugin needs of other containers or images | the sandbox service's `runtime` op; a container beside the sandbox: `register_container` |
| building, starting or ending a sandbox | the sandbox service |
| something every service needs (an error kind, a caller, a job kind's handling) | the service interface (`src/services/interface`) |
| an op's typed wrapper, or a helper that calls one | the service client (`src/interfaces/service`) |
| a name or a limit both a service and its callers check | the service, in layer 3; the service client imports it |
| what an orchestrator's tool does, or an event's delivery | the orchestrator driver (`drivers/orchestrator`); a tool's arguments and their shape: the delegation service |
| something several plugins or agents need (credential, proxy, agent word, kept state) | an op of the service that owns it, or a new service under `src/services/<name>/{host,container}` on the service interface, with its `service.json` |
| a file a plugin or an agent keeps on the host | an op of the service that owns it (credentials, plugin data, agent), never a write of its own (rule 34) |
| a new stage or manifest key | the plugin or agent interface |
| what a run is, or its configuration | the driver interface |
| a new kind of job a service runs plugin code in | the driver interface's job command (rule 35) |
| a new way to start runs | `drivers/<name>/` |

### Host processes

```
 web UI server (drivers/web)     orchestrator driver (drivers/orchestrator)   run.sh (drivers/cli)
   │ every service: the driver     │ every service: the driver; the delegation   │ sessions
   │                               │ service's requests, sessions, views         │ (in a terminal:
   │                               │ (events → triggers)                         │  its shell's env)
   ▼                               ▼                                             ▼
 systemd user units, one daemon per user each, every one at $HOME/.local/state/claude-sandbox/<dir>/daemon.sock
 (fixed, not XDG_STATE_HOME), on the service interface:
   sandbox      sessions/     ── holder.py, one per session; the run as a process of its own (runs.command()),
                                 which runs the container program: its image, its container; its run job:
                                 the run's hooks, one process; the runs' records, in runs/
   agent        agent/        ── per-run home copies; the user's agent login file
   credentials  credentials/  ── a run's /run/credentials; jobs: timed mints, token providers
   plugin data  plugin-data/  ── each plugin's entries, per run or per plugin
   credproxy    credproxy/    ── a route set per run, its sockets at /run/credential-proxy/<name>; jobs: providers
   delegation   delegation/   ── the orchestrator runs' sockets, mounted at /run/delegation in their containers
   poll         poll/         ── jobs: a project's catalog; one action; a worker per source, its calls one at a time
 every job and every holder in a systemd scope of its own: a daemon's restart ends none of them

 claude-sandbox-sweep-runs.timer (a systemd user timer install.sh registers beside the units, hourly)
   └─ run.sh --sweep-runs → the driver interface's sweep_deleted_runs: for each project a kept run names,
      poll's refresh; each kept run with no open item on its branch, and no kept child, forgotten
      (forget_run on every service); a project whose refresh failed is skipped
```

The web UI server and the orchestrator driver are user units too, each declared in its `driver.json` (WEB-210, ORC-76).
Every service daemon is a systemd user unit, enabled and started by install.sh (SVC-03; lingering on, SVC-04); a client
never starts one (SVC-08), and without systemd no run starts. A caller is the driver (no token, on the daemon's own
socket), a run's plugin or agent (`plugin:<name>@<run>`, `agent:<name>@<run>`), a polling job (`plugin:<name>`) or a
run's container (`container@<run>`, on a run socket); a token is the identity and its HMAC under the user's service key
(`$HOME/.local/state/claude-sandbox/service.key`, SVC-29), handed in the environment (`SANDBOX_SERVICE_TOKEN`) or on an
inherited descriptor, never on a command line.

<a id="the-session-daemon"></a>
### The sandbox service

```
 driver (the web UI's server, run.sh)                the driver interface's sessions.py, terminal.py
      │  start · list · attach · prompt · tell · stop · remove · watch          (ops for the driver alone)
      ▼
 sandbox service   daemon.py, sessions.py          $HOME/.local/state/claude-sandbox/sessions/daemon.sock
      │  every session: who it is (its run, its starter's project, role and branch),
      │  and a chat's conversation: its events folded, the prompts typed before its agent
      │  was ready, the question that is open, its side chats
      ▼
 holder.py, one per session    keeps what the process prints, takes what it is sent; on pipes (a
      │                        chat) or on a terminal of its own (a run started in a terminal)
      ▼
 the run, as a process of its own (runs.command()) ── open_run on every service it needs
      │   ▲ the run's spec, once after_host_stages are done
      ▼   │
 sandbox service ── the run's job (one process; the run's agent.py and plugin.py hooks, each with its own
      │             token; their run.pass_* · pass_socket · put_credential · data … go back over the wire)
      ▼
 the run's process asks for the run's container and is answered the command of the sandbox service's
 container program (SBX-03), which it runs on its own terminal or pipes (SBX-10): it builds the image and
 starts the container through the runtime port, the spec and the container's environment handed to it on
 an inherited descriptor (SEC-91); when the container is gone or the run's process ends, the session's tied
 containers are removed (SBX-14), then the run job runs the on_exit hooks and ends (SBX-04)
```

There are two kinds of session: a *chat* (on pipes, conversation understood) and a *terminal* (raw bytes, kept by the holder).

The container program (`src/services/sandbox/host/sandbox.py`) is the service's own code in the run's process tree, not
in the daemon, so a restart of the daemon ends no session (SVC-38). Which projects and project groups there still are,
which decides what images are old (INST-136), it asks with a command the driver interface names, each time it needs it.
Whether the runtime answers (after a boot, say) and a run's container's removal are ops of the driver alone.

**What the service keeps, as the driver asks for it**: three more ops of the driver alone, each with its wrapper in the service client.

| Op | Takes → answers |
|---|---|
| `records` | `op`, `args`: a `record.*` operation of the [storage port](#the-storage-port) with its fields, passed through as `runtime` passes the runtime port's, for the collections `run-records` and `offers` alone → the port's answer, or its error's kind and message; any other collection or operation is `refused` (SBX-17, SBX-18) |
| `sweep` | nothing → a stream: its first answer says that the caller holds the sweep, until its connection ends; a second caller meanwhile gets `conflict` (SBX-19) |
| `run_plugins` | `run` (a run's id on the services) → the names of the plugins the run started with, from the `ENABLED_PLUGINS` its `open_run` was given, or `null` where no such run is open; nothing else of the run's environment, which holds its secrets (WEB-305) |

**Containers tied to a session** (SBX-13..SBX-16): VS Code's and dev-server's demo. A plugin registers one with
`register_container(spec)`, from a hook or from a page command or server the web UI server runs for the run (SVC-67);
the service starts it, keeps its name with the run, and removes it when the session ends, or as it starts again where
the session ended meanwhile. A program that lasts as long as its container (`vscode.py`) asks for it with
`runtime("workload.inspect", …)` until it has ended.

### The delegation service and the orchestrator driver

```
 orchestrator run's container                          delegation service (L3)
   orchestrator-mcp ── /run/delegation (ro) ─────────►   the run's socket: container@<run>; the tool and its
                    ◄── its result, or an error ──────   arguments' shape checked (contract.py, ORC-159)
                                                             │ requests: a stream for the driver alone:
                                                             │ the open orchestrator runs with what each was
                                                             ▼ opened with, then each request, or its caller gone
 orchestrator driver (drivers/orchestrator)  ── answer(request, result | error) ──► delegation service
   what a tool may reach and does: roles, projects, records, sessions, forge operations (the driver interface)
   events of the polling service → the sessions' triggers (ORC-270..ORC-276)
```

One orchestrator driver is connected at a time (ORC-299). Without one the service waits 10 s, then refuses the
run's start (ORC-296) or answers the request `failed` (ORC-297); a request a driver took and did not answer is never
handed out again (ORC-298).

## The service interface

```
 caller (the driver interface · a run's job · a mint or provider job · a polling job ·
         a process a plugin starts · a page command or server of a plugin · the container, on a run socket)
   │  the service client (src/interfaces/service, layer 4: standard library only; on the host and in the
   │  image), each service's typed wrappers on the service interface's client half
   ▼  one JSON line a request, over the service's unix socket
 {"v":1,"op":"put","args":{"name":"vm-key","data":"…"},"token":"plugin:gcp-vm@<run>.<hmac>"}
   → {"ok":…}  |  {"error":{"kind":"refused","message":"plugin:gcp-vm@<run> may not call forget_run"}}
   stream:  {"ok":<snapshot>}  {"event":…}…  {"end":true}            first request on a connection: hello
   ▼
 server half (src/services/interface/server, layer 3): every service daemon is built on it
   ├─ the socket (0600 in its 0700 directory) · hello · ping · ops typed, args validated before the op runs
   ├─ errors: bad_request · unknown_op · refused · not_found · conflict · too_large · timeout · failed
   ├─ callers: no token on the daemon's own socket = the driver; a token = plugin:<n>@<run> ·
   │  agent:<n>@<run> · plugin:<n> (HMAC under the user's service key); a run socket = container@<run>;
   │  each op declares its callers, a refusal names caller and op
   ├─ runs: open_run (id, process, environment, what the service needs) · close_run · forget_run;
   │  a run's state goes when it closes or its process dies (noticed within 10 s); taken back on restart
   ├─ its state: a namespace of the storage port, its open runs' records among it (SVC-37) · its working files
   │  in $HOME/.local/state/claude-sandbox/<dir>: a run's read-only directory or run socket for its container
   └─ the job runner: one process per job, own session, own systemd scope, the command layer 5 names,
      the run's environment (a run's job) or the daemon's less the sandbox's settings (a polling job),
      its token in SANDBOX_SERVICE_TOKEN or on an inherited descriptor, killed at its timeout or 64 MiB
```

The wire is language-neutral (JSON values alone, ops described by `hello`), so a service or a client may be
written in another language without changing its callers.

What each service keeps, and where it lies, is in [What each service keeps](#what-each-service-keeps); its working
files are in [What stays out of the port](#what-stays-out-of-the-port). install.sh alone writes the environment file
(`~/.config/claude-sandbox/environment`) and the service key (`service.key`).

## How a run boots

```
run.sh (host: drivers/cli → the driver interface, src/interfaces/driver/host/runs.py, Python)
  ├─ loads the project's file, resolves the agent and the enabled plugins, validates config + capabilities
  ├─ works out the run's own branch name once when the run is created and keeps it with the run (SET-78);
  │  a resumed run takes it from there (SET-79); hands RUN_BRANCH (--branch's, else that one, SET-80)
  ├─ opens the run on the services it needs (open_run: its id, its process, its environment, what each needs:
  │  the credentials service the timed credentials and token providers the catalog declares); mounts the
  │  credentials service's run directory at /run/credentials (ro)
  ├─ the host stage: the sandbox service's run job (one Python process, no shell, alive until the container is
  │  gone or the run's process ends; the on_exit hooks run then, or within 5 s of a HUP/INT/TERM, PLG-41)
  │    ├─ the agent's agent.py on_home hooks, each enabled plugin's host stage in priority order (its plugin.py's
  │    │  on_start hooks), then the agent's agent.py on_start hooks, all in this process, each with its own
  │    │  token, add to the run's spec in the sandbox service over the wire
  │    └─ runs what they left for after (after_host_stages), in the order registered
  ├─ the credentials service mints the timed credentials (each mint a job; asking the token interface's
  │  providers, each a job too, where a plugin's mint asks for a token another provides) and refreshes them;
  │  a plugin puts and removes others at any time (put_credential, remove_credential)
  ├─ the sandbox service's container program (src/services/sandbox/host/sandbox.py), run by the run's process on its
  │  own terminal or pipes, handed the build args and the spec (SBX-03, SBX-10):
  │    image.build with AGENT, ENABLED_PLUGINS, … as its args (skipped when nothing it reads changed)
  └─ workload.run (the runtime port → the Docker broker, or your docker) → entrypoint.sh (root; layer 2)
       ├─ the agent's user takes your uid, /workspace is chowned to it
       ├─ root-stage.sh (the driver interface's)
       │    ├─ each enabled plugin's root-init.sh (setup that needs root: trust store, dockerd, packages)
       │    └─ merges settings-base.json + plugin settings.json → the agent's managedSettings path (0444)
       ├─ `setpriv` to `node`
       └─ agent-setup.sh (node; layer 2) → agent-stage.sh (the driver interface's)
            ├─ opens the briefing with the role's, bridges the host's credential proxies to their loopback ports
            ├─ the agent's agent-init.sh (seeds its own config for a non-interactive boot)
            ├─ each enabled plugin's agent-init.sh (auth, /workspace, guardrails, briefing)
            └─ the agent's launch.sh → $AGENT_LAUNCH_CMD + flags + [briefing]
                                       (run.sh --chat: → chat.mjs on the sandbox's own Node, the agent behind its chat bridge)
```

## The agent interface

| Path in `agents/<name>/` | Runs as | When |
|------|---------|------|
| `agent.json` | — | the manifest: `managedSettings`, `authTypes`, `git`, `settings`, `signIn`, `signedIn`, `suggest`, `takes`, `models` |
| `agent.py` | you | host: `register(api)` |
| `install.sh` | root | image build |
| `agent-init.sh`, `launch.sh` | `node` | container, before the plugins' agent stage / last |
| `chat.mjs` | `node` | the chat bridge, speaking `chat-wire.mjs` |
| `host/*.py` | you | the host helpers `agent.py` uses (`routes.py`, `credentials.py`) |
| `web/index.tsx` | browser | its part of the web UI |

## The plugin interface

| Path in `plugins/<name>/` | Runs as | When |
|------|---------|------|
| `plugin.json` | — | the manifest, read before anything else |
| `plugin.py` | you | host: `register(api)` |
| `install.sh` | root | image build, if the plugin is enabled |
| `root-init.sh`, `agent-init.sh` | root, `node` | container stages (POSIX `sh`, sourced) |
| `settings.json` | — | merged into the agent's managed policy |
| `bin/`, `tests/` | — | helpers, tests (left out of the image) |
| `web/index.tsx` | browser | its part of the web UI, bundled with the pages (left out of the image): what it adds to a session's chat, and pages of its own, each shown for a session in a browser tab of its own (`/page#<id>/<plugin>/<page>`); it is given the session's tool calls with what went in and came back (WEB-282, WEB-283) |
| `web/package.json`, `web/package-lock.json` | — | its web part's own JavaScript dependencies: the web build installs them as the lock file pins them and bundles them into the pages, never in the core's `web/package.json`, and the pages load nothing of them from elsewhere (WEB-289..WEB-291, SEC-85) |

**Manifest keys:** `name`, `description`, `title`, `priority` (default 50), `enabledBy` (`switch`\|`settings`), `requiredAgent`, `requiredEnv`, `sibling`, `scope`, `section`, `settings` (a setting, or a list's `items` or an object's `fields`, may give `keysFrom`, which the catalog resolves into `keys`: see [Settings](#declaring-settings)), `demo`, `authTypes`, `suggest`, `operations` (the operations the plugin provides, each with what it takes and answers: PLG-68) and `events` (for each source with an events function, the event names it emits: PLG-68).

### `plugin.py` — `register(api)`

| Registration | Runs |
|---|---|
| `on_start`, `after_host_stages`, `on_exit` | in the run's job (the sandbox service's run job, one process per run); handed `run` |
| `credential(name, interval, mint, timeout)` | a timed credential: `mint(run)` as a job of the credentials service, first after the host stages, then every `interval` seconds (CRED-06) |
| `source(name, interval, fn, timeout)`, `action(name, fn)` | in the polling service, a source's calls one at a time in its source's job worker, each action a job; handed `view` |
| `events(source, fn)` | in the polling service, in that source's job worker, after each of its calls that answers where a previous result exists: `fn(previous, current)`, the source's last two results as it returned them, previous kept across a new catalog; with no previous (a restart, a first poll, a new source) no call, that answer a baseline with no events (POLL-40, POLL-41, PLG-69), returns `[{name, branch, fields}]`; the names its manifest declares for the source alone are sent (POLL-42) |
| `map(jq)` | by the view's composer, over lower-priority plugins' items |
| `command`, `server`, `on_status` | by the web server; a page command or server of a run with its token as `plugin:<name>@<run>` (SVC-67), for the services' helpers above |
| `provide_token(type, mint, gives?, answers=…)` | through the token interface: a job of the credentials service per mint, its answer reused for the time it gives (CRED-11, CRED-12) |
| `provide(name, fn)` | an operation its manifest declares (the github plugin's `forge.create-branch`, `forge.merge`; PLG-55, PLG-68), registered as the plugin's action of that name: run by the polling service when the driver asks `views.provided` (see [The provider interface](#the-provider-interface)) |

`run` offers, each a call of the service that owns it on the service interface as `plugin:<name>@<run>`:

| Service | Helpers |
|---|---|
| sandbox | `pass_env`, `pass_value`, `pass_mount`, `pass_data_dir` (the project's data directory, which the sandbox service names, makes where missing and mounts: no host path from the hook, SBX-09), `pass_feature`, `pass_port`, `pass_build_arg`, `pass_socket` (a listening socket the sandbox service makes and mounts read-only, handed as a descriptor, SBX-06), `sibling_pass`, `plugin_siblings`, `plugin_spec`, `workspace_mirror`, `runtime(op, args)` (an operation of the [runtime port](#the-runtime-port), SBX-11, SBX-12), `register_container(spec)` (a container tied to the run's session, which the sandbox service removes, SBX-13, SBX-14) |
| credentials | `put_credential(name, data)`, `remove_credential(name)` (CRED-02, CRED-03), `token`, `has_token` |
| plugin data | `data.put`, `data.get`, `data.list`, `data.remove`, `data.append` (DATA-02, DATA-03), `data.path` (a working copy of the entry for a host program that reads a file, DATA-04) |
| agent | `agent_home_spec`, `agent_auth_provide` |
| credential proxy | `credential_proxy_serve` |
| delegation | `delegation_serve` |
| none (the run job's own) | `config`, `die`, `env`, and `token_fd()`: the plugin's token for a process it starts (the gcp-vm broker), on an inherited descriptor |

There is no `register_credential` and no `credentials_dir`: a plugin puts, removes or declares its credentials, and the credentials service alone writes `/run/credentials`.
`view` offers `config`, `env`, `repo`, `token`, `data` and `note`, as `plugin:<name>`.

The agent stage adds the agent-service helpers `agent_brief`, `agent_mcp_server`, `agent_mcp_tool_limit`, `agent_launch_wrap` and `agent_identity`.

### `agent.py` — `register(api)`

| Registration | Runs |
|---|---|
| `on_home` | in the run's host stage, before every plugin's host stage; handed `run` |
| `on_start` | in the run's host stage, after every plugin's host stage; handed `run` |
| `after_host_stages`, `on_exit` | as a `plugin.py`'s |
| `after_sign_in` | by the driver interface (`agents.py`), after a sign-in on the dashboard |
| `forget_run` | by the driver interface, once a run is deleted for good (at its last session's delete, or by the sweep for a kept run); handed its RUN_ID |

`run` is a `plugin.py`'s, as `agent:<name>@<run>`, plus `agent_auth_provided` and the agent service's home copy helpers `agent_home()`, `agent_home_copy(source, target, exclude)`, `agent_home_put(path, data)`, `agent_home_remove(path)` and `agent_home_prune(keep)` (AGS-02..AGS-04); an agent writes no file of the run's itself. `home.sh`, `host.sh`, `after-sign-in.sh` and `forget-run.sh` are refused.

### The token interface

```
 consumer plugin (github)                          provider plugin (token-auth)
   run.token(type, which) · run.has_token(type)      api.provide_token(type, mint, gives?, answers=…)
   view.token(type)                                     │
          │                                             │
          ▼                                             ▼
   credentials service (L3, its daemon)  ── only providers enabled in the request's configuration answer
          │                                  (a run's: its role · a view's: without role, hostTokens);
          │                                  each mint a job, its answer reused for the time it gives,
          │                                  per configuration (CRED-12, CRED-15)
          ▼
   a token, or None + why  →  a timed credential's mint (api.credential) → /run/credentials/<name> (ro)
```

### The provider interface

A plugin declares the operations it provides in its manifest (`operations`, PLG-68) and provides them,
so that a driver asks for one by its name alone and uses a plugin's work without naming the plugin
(rule 1); the core declares none (PLG-55). The forge operations, which the github plugin declares
(GH-26), are the first:

| Operation | Takes | Answers |
|---|---|---|
| `forge.create-branch` | `{name}` | `{created, message}` |
| `forge.merge` | `{number, base}` | `{merge_commit, message}` |

```
 provider plugin (github)                         driver (the orchestrator driver)
   api.provide(name, fn)                             views.provided(project, name, arg)
   └─ registers fn as its action `name`                 │ the project's view lists who provides what
                                                        ▼
   polling service: the one enabled provider's action, a job (POLL-18), as plugin:<name>
          │   none → "nothing provides it" · two or more → a configuration error naming them
          ▼
   its answer, checked against the shape its manifest declares, the declared fields alone handed on
```

An operation, or a source given an events function, that the plugin's manifest does not declare is
refused at `register` (PLG-57). `tests/unit/test_architecture.py`
holds the core to rule 1 here too: no plugin name, and no path to a plugin's section of the settings
(`plugins.<name>`), as a string literal in the code under `src/`, `drivers/` or `web/src`; comments,
docstrings and test code may name them (PLG-63).

### Settings

```
 $SANDBOX_SETTINGS_DIR (default ~/.config/claude-sandbox; no other variable names a file of it)
 system   settings.json
   └─ group    groups/<name>.json
        └─ project  projects/<name>.json
 role     roles.json  →  groupSettings.<group>
 auth     auth.json   (the authentications the settings name)
          ───────────────────────────────────────────────────────────
          laid side by side (scopes.py); a key in another layer's file is refused
```

The core's own settings (`kernel.json`) include, besides the agent, its profile, the target branch, the
model and the reasoning effort: the project's `repo` (`REPO_URL`, CFG-04), the group's `branchPrefix`
(`BRANCH_PREFIX`, SET-23) and a role's `orchestrates` per project group (`ORCHESTRATES=1`, ORC-222). No
plugin owns them: git-workspace reads `REPO_URL` and `BRANCH_PREFIX`, the orchestrator plugin reads
`ORCHESTRATES`, and the driver interface and the web UI decide from `orchestrates` alone which runs are a
group's orchestrators. git-workspace and the orchestrator plugin are switched on by their own `enabled`.

<a id="declaring-settings"></a>
Every setting is declared by its owner (`plugin.json`, `agent.json`, `kernel.json`) with a `scope` and a `section`, and no two owners read the same variable.

A plugin's setting may take the keys it allows from a file of the plugin's: `keysFrom: [file, key]` names a JSON file in the plugin's folder and an object in it (token-auth's `github-app/permissions.json`, TOK-65), and may sit on a setting, on a list's `items` or on an object's `fields`. The driver interface's catalog (`src/interfaces/driver/host/catalog.py`) resolves it into `keys`, that object's keys, so that drivers still read no manifest and see only `keys`. It resolves `file` inside the plugin's folder: a path that leaves the folder counts as unreadable. A plugin whose `keysFrom` file or key cannot be read is left out of the catalog, with a logged error naming the plugin and the file, as a plugin with any other broken manifest is.

### The project's view

| A source returns | Shown as |
|---|---|
| `lists` | sections of items on the project's panel |
| `run_items`, `session_items`, `live` | items on a run's session row |
| `branches`, `branches_error` | the start box's branches; the one marked `default` is the repo's default branch, which the orchestrator driver takes as a session's target where its run's record marks the target as the default branch (ORC-284) |
| `notes` | why there is nothing to list |
| `on_status` | a status command |

An item is `{title, url, ref?, note?, status?, status_text?, icon?, start?, on_delete?, branch?}`. A source may
return other keys, and items other fields, beside these: the view keeps all of it, and each client takes what it
needs (PLG-23).
An item's `on_delete` is `{action, arg, option?, ask?}`: `option` is the label of a button of its own in the delete dialog (WEB-294, PLG-66); without one, `ask` is the question of a Yes/No notice of its own (WEB-297).

## The driver interface

| Path in `drivers/<name>/` | Runs as | When |
|---|---|---|
| `driver.json` | — | read by the installers: `launchers`, `units`, `flags` (`unitArgs`) |
| `setup.sh` | you | `install.sh`'s install hook, for what a manifest cannot declare |

## The credential proxy

```
 HOST                                                       CONTAINER
 credential_proxy_serve NAME ROUTES (+ the run's env)       credential_proxy_forward (before agent stages)
   └─ the credential proxy's daemon (one per user, on the
      service interface): a route set per run,  unix sockets     forward.py: each socket → its loopback port
      adds the credential, enforces       ─── /run/credential-proxy/NAME (ro) ───►  agent sees containerEnv,
      allowMethods / allowPaths; HTTP data plane                 credentialEnv = "proxied-on-the-host"
        │ auth.provider (an agent's or plugin's code): a job per mint, its credential reused for the
        ▼ time its answer gives, until a file it names changes (CPX-03)
      provider job ── a refreshed user login → the agent service writes it (AGS-08)
```

A route set lives from its run's `serve` until `stop` or the run's close; its `${VAR}`s and proxy variables come
from the run's environment handed with `serve` (CPX-02). `auth.credential` is read by the proxy itself from the
authentication file for each request (UPX-29); only `auth.provider` is plugin or agent code, and runs as a job.

Route keys: `allowMethods`, `allowPaths`, `auth.credential` \| `auth.provider` + `auth.options`, `stream`, `brief` and `containers`.

## The polling service

```
 web UI server ───────┐  driver interface `views` (the driver alone):
 orchestrator driver ─┘  hello · get · subscribe · want · refresh · action   (the service interface's wire)
                         provided(project, name, arg): the one enabled provider's action (PLG-58)
                         subscribe streams the view and, beside it, the project's events {name, branch, fields}
          ▼
 polling service (L3, a systemd user unit)   $HOME/.local/state/claude-sandbox/poll/daemon.sock (0700)
   cache per project (memory) · schedule: min(interval, open wants) · compose.py: priority → map
          │ the service interface's job runner, own session, own scope:
          │   catalog P, action P PLUGIN NAME ARG: a short-lived job each
          │   worker P PLUGIN NAME: one long-lived job worker per source of a project with open wants,
          │     its calls one at a time · a timeout kills that worker alone
          │   after a new catalog, old workers finish their running call and end
          │   leftover processes swept only when a job or worker ends or is killed
          │   a source with an events function: after a call that answers, fn(previous, current) in the same
          │     worker; previous kept in memory across a new catalog (none after a restart or a first poll: no call);
          │     its events, those its manifest declares alone, sent once to the project's subscribers
          ▼
 views.py job: paths · catalog P · worker P PLUGIN NAME · action P PLUGIN NAME ARG
          ▼
 plugin.py  (supervised by in_process; as plugin:<name>: view.token → credentials, view.data → plugin data)
```

## The web server

```
 request → front.py (guard · plugin servers · demo subdomains)
         → api/     HTTP only; shapes in api/models.py → web/src/api/schema.ts (generated)
         → domain/  plain Python, no HTTP; shared state in domain/state.py
         → infra/   paths, processes, sockets, atomic files
         → driver interface
```

The API lives under `/api` (`/api/openapi.json`, `/api/docs`), as JSON in and out; an error is `{"error": …}` with status 400, 404, 405, 409 or 500.
Resources are `state`, `projects`, `sessions` (with `events`, `messages`, `model`, `effort`, `questions`, `tasks`, `sides` and plugin `commands`), `roles`, `groups`, `settings`, `auth`, `agents/<name>/sign-in` and `server/sync`.

## The runtime port

What the services ask of whatever runs the containers and builds the images (layer 2, `src/orchestration/host/runtime.py`,
RTM-01..RTM-06). A caller names no backend. The port checks a request's fields, hands it to the adapter of its one
backend, Docker, and answers in its own terms.

```
 L3 services → L2 runtime.py (the port: terms, checks, error kinds)
                 └─ docker.py (its Docker adapter: the port's terms ↔ the broker's operations)
                      ├─ /run/claude-sandbox/broker.sock (only NAME) → L1 broker.py (root) → Docker
                      └─ your own docker (unix socket only), where there is no broker
```

A **workload** is one program with its own root filesystem, started from an image: a container on Docker, a pod of one
container on Kubernetes. It is named by its `name`; its `id` is the backend's own and opaque. There is no state between
made and started, and none of the port's operations needs one.

| Operation | Takes → answers | On Docker (the broker) | On Kubernetes, later |
|---|---|---|---|
| `workload.run` | a workload; attached to the caller's input, output and terminal → its exit status, or detached → its name | `sandbox.create`, `sandbox.start` | create a pod, attach |
| `workload.exec` | name, `command` (a list: the whole argv), `user`, `workdir`, `input` → `{exit, stdout, stderr}` | `sandbox.exec` | exec, `user` and `workdir` set by a wrapping command |
| `workload.list`, `workload.inspect` | `labels`, or a name → a list of workloads, or the one: each exactly `{id, name, image, state, started, labels, ports, mounts}`, `state` one of `waiting`, `running`, `ended` | `sandbox.list`, `sandbox.inspect` | list, get |
| `workload.log` | name, `tail` → its output, a text | `sandbox.logs` | log |
| `workload.remove` | name; ended first where it runs → `true`, or `false` where there was none | `sandbox.remove` | delete |
| `image.build` | `name`, `context` (a context directory) or `recipe` (a recipe's text: a Dockerfile), `args`, `labels`, `newest_bases` → `{exit, output}`, also when the build fails | `image.build` | a builder and a registry |
| `image.list`, `image.remove` | `name` or `built`; `ids` → a list of `{id, names, labels, created}`; the list of the ids removed | `image.list`, `image.remove` | the registry |
| `runtime.info` | → `{nested_containers}`, `true` or `false` (RTM-05) | `host.info` | the cluster's runtime classes |

| A workload's field | Means | On Docker |
|---|---|---|
| `name`, `labels`, `image` | what it is called, whose it is, what it starts from (an image's name or id) | the same |
| `command`, `args` | the program in place of the image's own, a string (one program; `workload.exec`'s `command` is a list, the whole argv); its arguments, a list | `entrypoint`, `command` |
| `env` | its environment, every value a secret (SEC-92) | `env`, in the API's body |
| `user`, `workdir` | whom it runs as (always a string: a name, a uid or `uid:gid`), where it starts | the same |
| `mounts` | a list of `{source, target, readonly}`; `source` is `{host_path}` today | `mounts` |
| `features` | more than a plain workload has, a list of names: `tun`, `net_admin`, `kvm`, `nested_containers` (container engines of its own inside) | `tun`, `net_admin`, `kvm`, `sysbox` |
| `network` | `outbound` (out to the internet, reached by nobody unless `ports` says so) or `none` | `bridge`, `none` |
| `ports` | a list of `{port, host_ip, host_port}` it is reached at on the host | `ports` |
| `terminal`, `input` | it has a terminal; its input stays open for the caller | `tty`, `interactive` |
| `unprivileged` | no capability, and no way to gain one | `drop_capabilities` |
| `reaper` | an init process as its PID 1 (AGT-89) | `init` |
| `cleanup` | gone by itself once it has ended | `remove` |
| `host_services` | the host's own services answer at `host.docker.internal` | `host_gateway` |

An operation that does not succeed answers one of the kinds `refused`, `not_found` and `failed` (RTM-04), which are kinds of
the service interface's too, so the sandbox service hands them on as they are.

**Named now, built with their first caller.** The host side moves from systemd to containers in five stages: (1) these layers
and this port; (2) the [storage port](#the-storage-port) for the services' state; (3) the services over TCP, with no process ids between them;
(4) networks, volumes and secrets, and containers per run; (5) the images and the compose file. The first stage builds
none of the terms below, and the stage that does uses these names and meanings:

| Term | Means | Operations | Stage |
|---|---|---|---|
| **watch** | the workloads that carry some labels as they change: a snapshot, then each change with its exit status, so that a service learns of an end without a process id | `workload.watch` | 3 |
| **network** | a named group of workloads that reach each other by name, and whether it leads out; no subnet, bridge or driver in its terms | `network.create`, `network.list`, `network.remove`; a workload's `networks` | 4 |
| **volume** | named storage that outlives a workload, mounted whole or by a path in it | `volume.create`, `volume.list`, `volume.remove`; a mount's `source` `{volume, path}` | 4 |
| **secret** | named values a workload gets as read-only files, replaced while it runs | `secret.put`, `secret.remove`; a mount's `source` `{secret}` | 4 |

<a id="not-neutral-yet"></a>
### Not neutral yet

| Term | Why | Goes |
|---|---|---|
| a mount's `{host_path}` | the services hand containers files and sockets of the host by path; another node has no such path | stage 4 (volumes, secrets) |
| `ports`' `host_ip`, `host_port` | the demo is published on an address of the host (DEV-59) | with the per-run networks (stage 4) |
| `host_services` | the name `host.docker.internal` is Docker's, and what runs in a sandbox uses it | open: no stage removes it |
| `image.build` | it builds where the workloads run, and an image is found there by name or id, with no registry between | with the second backend |

### The Docker broker

The Docker backend, layer 1 (`src/broker`). Its operations are its own, in Docker's terms.
It runs as root from `/usr/local/lib/claude-sandbox`; `sandbox.create` becomes a body for Docker's API, every other operation a
checked argv.

| Op | Takes |
|---|---|
| `sandbox.create` | name, image, env, mounts, features, ports, network, user, workdir, entrypoint, command, labels, … |
| `sandbox.start/stop/remove/exec/inspect/logs/list` | your own containers only |
| `image.build` | tag, build_args, labels, target; the build context as a tar |
| `image.list`, `image.remove`, `host.info` | — |

## The storage port

What the services keep their state through (layer 2, `src/orchestration/host/storage.py`, STO-01..STO-14). A caller names
no backend. The port checks a request, hands it to its one backend, plain files (layer 1, `src/storage/`), and answers in its own terms.

```
 L3 a service: its daemon, a session's holder
      │  opens its own namespace, naming its collections: each one's shape and how many parts its key has
      ▼
 L2 storage.py (the port: terms, checks, limits, error kinds)
      ▼
 L1 files.py (in the caller's own process) → $HOME/.local/state/claude-sandbox
```

**How a service uses it**: `Storage(service, collections, env=None)` opens the namespace of `service`, one of `sandbox`, `agent`,
`credentials`, `plugin-data`, `credproxy`, `delegation` and `poll`. `collections` is `{name: (shape, parts)}`: the shape
`"record"`, `"log"` or `"blob"`, and how many parts a key has. `env` is the environment whose `HOME` counts, by default the
process's own. `.ask(op, args)` carries out one operation of the table below, `args` a dict of its fields, and returns its
answer (`None` for none) or raises an exception with a `kind` and a `message`, as the runtime port does.
`Storage.over(backend, service, collections, env=None)` is the same over the backend `src/storage/<backend>.py`: for the
contract test alone (STO-13), never for a service (STO-03, STO-14).

| Term | Means | In a database, later | In an object store, later |
|---|---|---|---|
| **namespace** | everything one service keeps; no operation reaches another's | a schema, with credentials of its own | a bucket or a prefix, with credentials of its own |
| **collection** | a service's items of one kind and one shape | a table | a prefix |
| **key** | what names an item in its collection: 1 to 4 parts, each a text; every key of a collection has the same number | the primary key's columns | the rest of the object's name |
| **record** | one JSON value, read and replaced whole | a row | an object |
| **log** | a sequence of bytes that grows at its end; a **position** is a count of bytes from its start | rows of chunks | numbered objects and a list of them |
| **blob** | bytes, read and replaced whole | a large object | an object |
| **version** | an opaque text that stands for a record's value as it was read | a column | the entity tag |

| Operation | Takes → answers |
|---|---|
| `record.get` | collection, key → `{value, version}`, or none |
| `record.put` | collection, key, `value`, `expect` (optional: a version, or that there is no such record yet) → its new version |
| `record.remove` | collection, key, `expect` (optional) → `true`, or `false` where there was none |
| `record.list` | collection, `under` (optional: the first parts of a key) → each such record, in the order of their keys: `{key, value, version}`, or `{key, error}` for one that cannot be read |
| `log.append` | collection, key, `data`, `limit` (optional: the most bytes the log may then hold) → the position after it; the log is made where there is none |
| `log.read` | collection, key, `start` (a position; negative: that many bytes before the end; by default 0), `most` (optional) → `{start, data, end}`, `end` the log's end as it was read, or none |
| `log.put` | collection, key, `data` → the position after it: the log replaced by one that holds `data` |
| `log.list`, `log.remove` | collection, `under` → the keys, in their order; collection, key → `true` or `false` |
| `blob.put`, `blob.get`, `blob.remove` | collection, key, `data` → nothing; → the bytes, or none; → `true` or `false` |

- **`key`, `under`**: lists of texts. `under` holds the first parts of a key, or is left out for the whole collection. Lists
  are in the order of their keys, compared part by part.
- **`data`**: bytes, in a request and in an answer.
- **`expect`**: a version; or `None`, which says that there is no such record yet. Left out, it sets no condition: `None` and
  left out are not the same. A version named for a record that is gone is a `conflict`, for a removal too.
- **An unreadable record in a list**: `{key, error: {kind: "failed", message}}`, in its place among the others (STO-11).

A part of a key is 1 to 200 letters, digits, `_`, `.`, `-` and `/`, starts with none of `.`, `-` and `/`, and holds no `..`
and no `//`. A `/` in a part means nothing to the port.

**What the port guarantees**, whichever the backend (each has its case in the contract test, STO-13):

| | |
|---|---|
| Seen at once | what an operation has answered, every later operation of any process sees |
| Replaced whole (STO-05) | a reader finds a record, a blob or a replaced log as one writer left it, the one before or the new one: never a mixture, a part, or nothing in between |
| No lost change (STO-06) | a `record.put` or `record.remove` with `expect` takes effect only where the record's version is still that one; of two that expect the same version and put different values, one takes effect and the other is told `conflict` |
| In order (STO-07) | appends to a log follow one another in the order they were answered, each whole, never one inside another, from however many processes |
| A log read while it grows (STO-08) | an unbroken run of bytes from `start`, everything answered before the read among them; its end may be an append not answered yet, or the beginning of one |
| A process killed (STO-09) | what was answered stays; the operation it was in took effect or did not, and a cut append may have left its beginning |
| Limits (STO-10) | a record's JSON text and one append or `log.put`: 16 MiB; a blob: 1 GiB; a log: its `limit`, else none |
| Errors | `refused` (not in the vocabulary, STO-04), `conflict`, `too_large`, `failed` (the backend could not, or what is kept cannot be read, STO-11): kinds of the service interface's too. An operation that fails leaves the item as it was. A message names the item by its collection and key, and may name a file or a directory by its name or path (a directory that is a link or not the user's own, always: SEC-94), never a content (SEC-95) |

**What it does not**: no operation spans two items, so a service that keeps several of one thing removes first the one it
finds the others by. It tells nobody of a change. And it does not promise that the last writes before the machine itself
goes down (a power cut) are there afterwards, or whole: the file backend leaves that to the kernel, as the services did
before the port. A caller takes what it then cannot read as `failed`, never as missing.

### What each service keeps

The file backend keeps each item where the service kept it before there was a port, so that an installation's state is read
where it lies and nothing is migrated (STO-12). This table is the file backend's alone: a service names its collections and
keys, never a file. A collection it does not list lies at `<the service's directory>/<collection>/<key's parts>`. A `/` in a
key's part is a `+` in a file's name.

| Service | Collection (its key) | Shape | Holds | File, under `$HOME/.local/state/claude-sandbox/` |
|---|---|---|---|---|
| each but poll | `runs` (run) | record | an open run: its process, environment and arguments, and what the service keeps of it (sandbox: its spec and job; agent: what plugins and agent said; credentials: owners and deadlines; credproxy: its route sets; delegation: what its socket serves) | `<dir>/runs/<run>/run.json` |
| sandbox | `sessions` (session) | record | who a session is | `sessions/<session>/meta.json` |
| | `conversations` (session) | blob | what is known of it, a chat's conversation folded: replaced whole | `sessions/<session>/state.json` |
| | `output` (session) | log | what its process printed; its holder alone appends | `sessions/<session>/out` |
| | `processes`, `exits` (session) | records | the process its holder started, and how it ended; its holder puts them | `sessions/<session>/pid`, `…/exit` |
| | `tied` (run) | record | the containers tied to a run's session | `sessions/runs/<run>/tied.json` |
| | `run-records` (RUN_ID) | record | a run's record, for the driver interface (SBX-17) | `runs/<RUN_ID>.json` |
| | `offers` (`offers`) | record | what each project's agent last offered, for the web UI (SBX-17) | `offers.json` |
| agent | `homes` (run) | record | which home copy is the run's | `agent/runs/<run>/home.json` |
| plugin data | `run-entries` (plugin, run, key) | log | a plugin's entry of a run | `plugin-data/runs/<run>/entries/<plugin>/<key>` |
| | `entries` (plugin, key) | log | a plugin's own entry | `plugin-data/plugins/<plugin>/<key>` |
| poll | none | | its views are in memory (POLL-20) | |

- **A conversation is a blob, not a log.** Its events are folded as they come: a streamed word goes into a text already
  there, a result into its tool call. What only grows is the holder's output, which is the log a daemon catches up from,
  by position.
- **A plugin's entry is a log**, since a plugin may both replace an entry (`data.put`: `log.put`) and add to it
  (`data.append`: `log.append` with the limit of DATA-07).
- **A run's record is read, changed and written by several processes** (run.sh, the web UI server, the orchestrator driver, the sweep). They
  change it by its version (SBX-18), which takes the place of the lock on the records' directory. Of a resume and a
  sweep that meet at a kept run the first to change the record wins (SVC-60): the sweep marks it as being deleted before it
  tells any service, and removes it last, so that a sweep cut short is taken up by the next; a resume that finds it so
  marked stops with an error (SVC-70), since some service may have removed its part of the run already. That one sweep runs at a time (SVC-62) is no
  state: the sandbox service holds it for the sweep's connection (SBX-19).

### What stays out of the port

| What | Where today | Why | Goes |
|---|---|---|---|
| a service's socket; a session holder's | `<dir>/daemon.sock`, `sessions/<session>/sock` | no state | stage 3 (TCP) |
| a run's sockets: `pass_socket`'s, the delegation service's, a route set's with its `routes` list | `sessions/runs/<run>/sockets/`, `delegation/run-<run>/`, `credproxy/runs/<run>/<set>/` | mounted into containers, made anew from the run's record | stage 4 (networks) |
| a run's credentials | `credentials/runs/<run>/credentials/` | secrets with a lifetime, mounted | stage 4 (secrets) |
| an agent's home copies, a project's data directory, the vs-code plugin's data directory, a run's mirror | `agent/homes/<agent>/<RUN_ID>/`, `~/.local/share/claude-sandbox/{data,vscode}/`, `~/.agent-workspaces/` | file trees mounted into containers | stage 4 (volumes) |
| the working copy `data.path` answers | `plugin-data/runs/<run>/files/<plugin>/`, `plugin-data/files/<plugin>/` | ssh reads its keys and known hosts by a file's path | stage 4: a plugin's program in a container of its own makes its file itself, and the op goes |
| a holder's own log | `sessions/<session>/log` | its standard error, a descriptor | stage 4 (its container's log) |
| the image build's lock | `${XDG_STATE_HOME:-~/.local/state}/claude-sandbox/build.lock` | a lock the kernel holds for a process; the runtime side's, not a service's | stage 4: run containers share no file |
| a run's starter's environment | a file in `/tmp`, for as long as the run's process | handed from a process to its job | stage 4 |
| a plugin's server's socket and log | a directory in `/tmp`, the web UI server's | no state | stage 3 (plugin code out of the drivers) |
| the user's agent login file | `~/.claude/.credentials.json` | the user's own; the agent's CLI reads and locks it by its path | stage 5: how the agent service's container reaches it is open |
| the settings, `auth.json` and `auth-files/` | `~/.config/claude-sandbox/` | configuration the user edits | stays |
| the environment file, the service key, the units | `~/.config/…`, `service.key` | install.sh's | stage 5 |

What a service keeps in memory alone stays there: the polling service's views, the credentials service's and the credential proxy's reused tokens.

### Not neutral yet: what is kept

None of the port's terms names a file system. Some of what is kept still names this host:

| What | Why | Goes |
|---|---|---|
| a process id and its start in `runs`, `processes` and the gcp-vm broker's entry | a service looks at `/proc` for whether a run, a job or a holder lives | stage 3 (liveness through the runtime port) |
| host paths in a run's spec, its route sets and its agent's home as handed | a mount's `{host_path}` ([the runtime port](#not-neutral-yet)) | stage 4 |
| `data.path`, an op of the plugin data service | see above | stage 4 |

## Feature mechanics

| Feature | Where |
|---|---|
| Image build skipped when inputs unchanged | label digest on the image (`image.py`) |
| Docker build cache sized once | `src/orchestration/host/configure-build-cache.sh` |
| Agent user takes the host uid | `entrypoint.sh` (`HOST_UID`) |
| Chat bridge per agent, one event set | `agents/<name>/chat.mjs` → `chat-wire.mjs` |
| Claude retries a failed turn (AGT-67..73) | `agents/claude/chat.mjs` |
| Agent home copies without credentials | `agents/{claude,copilot}/agent.py` (`on_home`: what to copy and keep out) → the agent service's copy ops (AGS-02..AGS-04) |
| Agent credential-proxy routes | `agents/<name>/host/routes.py`, `host/credentials.py` (a provider: a job of the credential proxy; a refreshed login written by the agent service) |
| Plugin build selection | `ENABLED_PLUGINS` build arg |
| token-auth kinds | `plugins/token-auth/<kind>/` (`mint.py`, container side) |
| Demo lock per branch (DEV-80..91) | the sandbox service's sessions, `sessions.demo_locks` |
| Orchestrator tools | `plugins/orchestrator/bin/orchestrator-mcp` → `src/services/delegation` → `drivers/orchestrator`, which does what they ask (ORC-295); served only where the run has `ORCHESTRATES=1` (ORC-222, ORC-223) |
| Event triggers (ORC-269..ORC-276) | `drivers/orchestrator`: the orchestrator driver watches every session of the sandbox service, wants and subscribes to each project with a live session whose role's `triggers` (taken at its start) are not empty, and sends each event's filled message (field values as tagged, cut, control-free data, ORC-283) to the live sessions one of whose branches is the event's (ORC-284: the branch its run's record works on, and the run's target branch the record keeps, SET-88, the default branch named by the project's view as last sent; never the branches of an orchestrator's sessions) through `held.prompt`, once per trigger, each time the polling service sends one, keeping no record of events sent; a message to an orchestrator's own session ends its open `wait_sessions` with an empty list (ORC-285); a session's triggers from its start are kept in its run's record, so that they hold across restarts (ORC-270); an ended session's is dropped and logged |
| Orchestrator's branches and merges | `drivers/orchestrator` → `views.provided` → the forge provider's action (the github plugin's `api.provide`, GH-26); the orchestrator's branch on the project it was started on is created at run start through the same route (`views.provided` → `forge.create-branch`, ORC-236) |
| The run's branch | worked out once by the driver interface (`runs.py`) and kept with the run (SET-78); git-workspace reads `RUN_BRANCH`, the orchestrator driver the kept name (ORC-180) |
| A pull request's run | the run's record keeps the branch it works on, its project, role and parent (SET-82, SET-83), and its target branch as resolved at creation, `{branch}` expanded, or that it is the default branch (SET-88); the web UI looks a pull request's head branch up among the records (WEB-44): **Resume** the top orchestrator run (WEB-312), else **Continue on this branch** (WEB-316) |
| Deferred forget | deleting a run's last session forgets it, or keeps it marked deleted while an open item is listed on its branch or a child of it is kept (SVC-53..SVC-56); the sweep timer alone forgets a kept run later (SVC-57..SVC-65), since no service daemon calls another (rule 8) |
| gcp-vm broker | `plugins/gcp-vm/host/broker.py`, one per run, a child of the run's job: its socket from `run.pass_socket` (inherited), its token on an inherited descriptor, its keys, known hosts and log in plugin data, the agent's key via `put_credential` / `remove_credential` |
| VPN services (NetBird, AnyConnect) | `plugins/vpn`: the host mints NetBird's setup key and logs in to AnyConnect (`openconnect --authenticate`), handing the container a key or a cookie in `/run/credentials`; the container's `openconnect` routes only the split networks |
| dev-server's and gcp-vm's web UI items | entries of the run in the plugin data service, read back by their sources (DATA-09) |
