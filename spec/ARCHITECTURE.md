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
13. **A driver reads no manifest and runs no plugin or agent code.** It asks the driver interface, whose part a driver's or a run's process imports loads no `plugin.py` or `agent.py` and starts no program of theirs either: that code runs in the [job executors](#jobs-and-their-executors) alone (SVC-83, SEC-81).
14. **New code goes where its kind lives** ([table](#where-new-code-goes)).

"Uses" means an import, a path into another component, a call of its shell function, or a read of its variable. A comment may name anything.

**Host processes and sessions**

15. **All host services (the web server, the orchestrator driver, every service daemon and the user's executor) take their environment from one file** (`~/.config/claude-sandbox/environment`). A missing, linked or foreign-owned file stops the service; systemd never reads it.
16. **A session's conversation lives in the sandbox service** (the session daemon); drivers keep none of it.
17. **A session's process belongs to its holder, a run's hooks to its run job under the run's executor**, holder and executor each in a systemd scope of its own, so a service daemon's restart or crash ends no session and no run (SVC-38). Both connect to the services, which never look for them.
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
29. **Secrets never appear on a command line.** Container env goes in the API body or on stdin; a caller's token in the environment, on an inherited descriptor or on an executor's connection (SVC-32).
30. **The web server has its own three layers** (`drivers/web`: `api/` → `domain/` → `infra/`). Modules are referenced by module name, and `async` stays at the edge.
31. **Container scripts use the standard library only.** Host code runs in the uv environment (`pyproject.toml`, `uv.lock`).
32. **The host is Python; only the installation is bash.** `install.sh`, `install-host.sh` and what they run (a driver's `setup.sh`, `configure-build-cache.sh`) are bash; the launchers `run.sh`, `drivers/web/serve.sh` and `drivers/orchestrator/serve.sh` are POSIX `sh` that start Python; nothing else on the host is a shell script. The container side may be either.

**The services** (see [The service interface](#the-service-interface))

33. **Every service is one systemd daemon per user on the service interface** (`src/services/<name>/`, its user unit in `service.json`): one wire over TCP, one set of error kinds, every caller named by its token, runs opened and closed by the driver interface. No gateway stands in front of them, and none runs without systemd.
34. **A service alone writes what it keeps.** Its state is in a namespace of its own of the [storage port](#the-storage-port), which no other service opens; its working files (run sockets, what it has mounted into containers) are in its directory (`$HOME/.local/state/claude-sandbox/<dir>`). Everyone else asks it through the service client: the runs' records the sandbox service, a run's credentials the credentials service, the web UI's items and a plugin's private state the plugin data service, an agent's home copies and the user's agent login the agent service. The plugin interface's `pass_socket` helper makes its socket in the directory the sandbox service made for it (SBX-06), until stage 4. One named exception, to revisit later: the vs-code plugin writes its per-run data directory (`~/.local/share/claude-sandbox/vscode/<RUN_ID>`, its `settings.json`) itself, the VS Code sibling container's read-write working directory (DATA-10, SVC-50). `tests/unit/test_architecture.py` checks it (SVC-51): a guardrail, like rule 25, not OS isolation.
35. **Plugin and agent code runs only as a job, under a job executor, never under a service or a driver**: one process per call (a run's hooks: one per run; a polling source's calls: one long-lived job worker per source, its calls one at a time), in a session of its own, killed at its timeout with all it started. A service names a job's kind and arguments; the driver interface alone knows the command (SVC-41, JOB-09). A service still knows no plugin.

**The runtime** (see [The runtime port](#the-runtime-port))

36. **The runtime port's terms name no product.** Docker is known to its Docker adapter and the broker alone (RTM-01, RTM-06). A term that cannot be neutral yet is [listed](#not-neutral-yet), with the stage that removes it.
37. **A container a plugin starts beside the sandbox is tied to its run's session** (`register_container`). The sandbox service removes it once the session ends (SBX-13, SBX-14); the plugin has no removal of its own.

**The storage** (see [The storage port](#the-storage-port))

38. **A service reaches its state through the storage port alone, and assumes no local directory for it.** What is no state (sockets, trees mounted into containers, short-lived credentials, the user's settings) [stays out of the port](#what-stays-out-of-the-port), and each such file is listed there with the stage that takes it (STO-01, STO-14).
39. **The storage port's terms name no file system.** Paths, modes, renames and locks are known to its file backend alone (layer 1); an item is named by its collection and its key.
40. **A driver and the driver interface keep no state of their own on the host.** What they keep is a record of the sandbox service (SBX-17), its content theirs to understand.

**The network** (see [The service interface](#the-service-interface))

41. **A service is found by its name and nothing else.** Its address comes from `CLAUDE_SANDBOX_SERVICES` or its manifest, and only the service interface looks it up (SVC-71, SVC-84). No caller names a port, a path or a socket of a service, and none assumes that it is on the same machine.
42. **A caller is its token, never its address.** The driver has one too. Networks will decide only who can reach a service (SEC-103).
43. **No process ID crosses from one component to another.** A run, a session and an executor are known by their ID, and live while they hold a connection open (SVC-76, SBX-27, JOB-05, SVC-82). Within one process tree its own supervisor may look for its descendants and signal them: that ID never leaves the tree ([jobs](#jobs-and-their-executors)).
44. **The service key is the services' alone.** Everyone else is handed a token, or, the driver, reads its own (SEC-101).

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
 ║     the job executors and the job commands: run job · mint · provider · catalog · source · action · page ·    ║
 ║     status · suggest · sign-in · models · forget: a part of its own, which no driver imports                  ║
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
                               │ the wire, over TCP to a service's address, with the caller's token (container@<run>: on a run socket)
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L3  SERVICES      src/services/<name>/{host,container}/ · one daemon per user each, a systemd user unit       ║
 ║                   (service.json) · no service calls another · no gateway in front of them                     ║
 ║                                                                                                               ║
 ║   service interface   src/services/interface/{server,wire.py}   the base of layer 3, not a service            ║
 ║     server/  its address (loopback, SEC-96) · lifecycle · hello with proof · ping · typed and stream ops with ║
 ║              validated args · one set of error kinds · callers by token, each op declaring its callers ·      ║
 ║              open_run / hold_run / close_run / forget_run (a run held by no connection is closed) · its state ║
 ║              in a namespace (L2) · a run's read-only dir or run socket for its container · the jobs it has    ║
 ║              for the executors connected to it                                                                ║
 ║     wire     {"v":1,"op","args","token"} → {"ok"} | {"error":{kind,message}}; streams: {"ok":snapshot},       ║
 ║              {"event"}…, {"end":true}; hello first; JSON alone, language-neutral                              ║
 ║                                                                                                               ║
 ║   sandbox       (the session daemon) every session and its conversation · a run's host stage: its hooks as    ║
 ║                 the run's job · pass_* · pass_socket · pages' code · runtime · tied containers · the          ║
 ║                 container program: a run's image and container · the runs' records, for the driver interface  ║
 ║   agent         plugins say, the agent gets (auth provided, home handed) · per-run home copies · the user's   ║
 ║                 agent login file (AGS-08) · the agents' sign-in, suggestions, models and forget-run hooks     ║
 ║   credentials   put · remove · timed mints as jobs · token providers as jobs, cached · /run/credentials (ro)  ║
 ║   plugin data   the web UI's items · a plugin's private state (keys, known hosts, pids, logs, caches), per    ║
 ║                 run or per plugin                                                                             ║
 ║   credproxy     serve(routes) · stop: a route set per run; its data plane stays HTTP; providers as jobs       ║
 ║   delegation    the orchestrator runs' sockets · a request's shape checked, handed to the orchestrator        ║
 ║                 driver, answered with its answer                                                              ║
 ║   poll          views: get · subscribe · want · refresh · action · status · suggest; a job worker per source  ║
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
layer 4's or above. A service reaches code of a higher layer only as a job it names (rule 35) or the command its
`open_run` handed it (the run's executor), and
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
| a program that starts plugin or agent code, for whomever | a kind of job of the driver interface's, and an op of the service whose it is ([jobs](#jobs-and-their-executors)); never a process of a driver's or a service's |
| a new caller of a service | an identity of the wire (SVC-25), its token handed to it; the ops it may call declare it |
| something that must know whether a run or a session lives | the service it is open on, or `data.runs()`; never a process ID |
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
| a new kind of job | the driver interface's jobs (rule 35), listed under [Jobs](#jobs-and-their-executors) |
| a new way to start runs | `drivers/<name>/` |

### Host processes

```
 web UI server (drivers/web)     orchestrator driver (drivers/orchestrator)   run.sh (drivers/cli)
   │ every service: the driver     │ every service: the driver; the delegation   │ sessions
   │                               │ service's requests, sessions, views         │ (in a terminal:
   │                               │ (events → triggers)                         │  its shell's env)
   ▼                               ▼                                             ▼
 systemd user units, one daemon per user each, each on the service interface at its address (name, port), its state
 and working files in $HOME/.local/state/claude-sandbox/<dir> (fixed, not XDG_STATE_HOME):
   sandbox      sessions/     ── it starts holder.py, one per session; the run as a process of its own
                                 (runs.command()), which runs the container program: its image, its container; and
                                 each run's executor; the runs' records, in runs/
   agent        agent/        ── per-run home copies; the user's agent login file
   credentials  credentials/  ── a run's /run/credentials; has jobs: timed mints, token providers
   plugin data  plugin-data/  ── each plugin's entries, per run or per plugin
   credproxy    credproxy/    ── a route set per run, its sockets at /run/credential-proxy/<name>; has jobs: providers
   delegation   delegation/   ── the orchestrator runs' sockets, mounted at /run/delegation in their containers
   poll         (none)        ── has jobs: a project's catalog; one action; a worker per source, its calls one at a time
 the job executors, which take the services' jobs from them and start every one of them:
   the user's executor   claude-sandbox-jobs.service: the jobs without a run
   a run's executor      one per open run, started by the sandbox service: the run's job and the run's other jobs
 every holder and every run's executor in a systemd scope of its own: a daemon's restart ends none of them

 claude-sandbox-sweep-runs.timer (a systemd user timer install.sh registers beside the units, hourly)
   └─ run.sh --sweep-runs → the driver interface's sweep_deleted_runs: for each project a kept run names,
      poll's refresh; each kept run with no open item on its branch, and no kept child, forgotten
      (forget_run on every service); a project whose refresh failed is skipped
```

The web UI server and the orchestrator driver are user units too, each declared in its `driver.json` (WEB-210, ORC-76).
Every service daemon is a systemd user unit, enabled and started by install.sh (SVC-03; lingering on, SVC-04); a client
never starts one (SVC-08), and without systemd no run starts. Who calls them, and how each gets its token, is in
[Callers and their tokens](#callers-and-their-tokens).

<a id="jobs-and-their-executors"></a>
### Jobs and their executors

A **job executor** is one program of the driver interface (layer 5), on layer 4's service client. It connects to the services
as a client and takes their jobs, as the orchestrator driver takes the delegation service's requests: no service
calls it, nothing has to find it, and it listens nowhere. So stage 4 only starts the same program in a container, one
for each run and one for the user, with the same token and the same addresses.

The program is `src/interfaces/driver/host/executor.py`, without arguments. With a token of `executor@<run>` in
`SANDBOX_SERVICE_TOKEN` it is that run's executor, started by the sandbox service; with none it is the user's, which reads
`executor.token` and runs as the unit `claude-sandbox-jobs.service`. install.sh registers that unit itself: it is of no
service's or driver's manifest (JOB-03).

```
 service (sandbox · credentials · credproxy · poll · agent)            job executor (executor@<run> or executor)
   │  a call that needs plugin or agent code                              │ connects by name, with its token (JOB-05)
   │  ◄──────────────── jobs: a stream, its first request ─────────────── │
   │  {"start": {id, kind, args, input, env?, tokens, timeout?}}  ──────► │ a supervisor per job (a child subreaper)
   │  {"say": {id, line}}   a line for a job worker               ──────► │   └─ views.py job KIND ARGS…, its own session
   │  {"end": id}           no longer wanted: killed              ──────► │
   │  ◄──── job(id, out | err | exit | error, last)  requests ≤ 1 MiB ─── │ kills it at its timeout or past 64 MiB, with
   ▼  the call's answer                                                   ▼ everything it started (SVC-42, SVC-43)
```

Two ops of each service that has jobs, the executors' alone:

| Op | Takes → answers |
|---|---|
| `jobs` | `running?`: the ids of the jobs it kept while the service was away (JOB-08), left out where there are none → a stream, whose events are `{"start": {id, kind, args, input?, env?, tokens, timeout?}}`, `{"say": {id, line}}` and `{"end": <id>}`; `refused` where they name a run's job the service has given up (JOB-14); `conflict` where one of its identity is connected (JOB-10) |
| `job` | `id`, and any of `out`, `err` (a part of what it printed, in base64), `exit` (its status, an integer; -N: killed by signal N) or `error` (`{kind, message}`: killed at its timeout, `timeout`; past 64 MiB, `too_large`; not started, `bad_request`), and `last` (`true`: the job is over) → nothing |

`args` is a list of texts and `input` a text, the job's standard input; `tokens` is `{identity: token}`; `env` is there for a
run's job alone; `timeout` is in seconds, left out for what lasts. An executor starts `views.py job KIND ARGS…`. The `job`
requests go in their order over a second connection, opened with the first of them (SVC-85).

| Kind of job and its arguments | For | Executor | As | Lives |
|---|---|---|---|---|
| `stage RUN`: the run's job, its hooks (SBX-01) | sandbox | the run's | the job itself as `agent:<name>@<run>`; handed a token for the agent and each plugin | the run; kept when the service goes (JOB-08) |
| `page-command PLUGIN NAME [ARG]`, `page-server PLUGIN` (SBX-22, SBX-23) | sandbox | the run's | `plugin:<name>@<run>` | 20 s; the run, kept when the service goes |
| `page-forget PLUGIN RUN_ID` (SBX-25) | sandbox | the user's | `plugin:<name>` | 120 s |
| `mint plugin\|agent OWNER CREDENTIAL` (CRED-06) | credentials | the run's | `plugin:<name>@<run>`, `agent:<name>@<run>` | its timeout |
| `provide PLUGIN TYPE WHICH`, `gives PLUGIN TYPE` (CRED-11) | credentials | the run's | `plugin:<name>@<run>` | 30 s |
| `view-provide PROJECT PLUGIN TYPE WHICH`, and the `catalog` it needs | credentials | the user's | `plugin:<name>` | 30 s |
| `credential-provider PATH OPTIONS` (CPX-03), `OPTIONS` as JSON | credproxy | the run's | whoever served the route | 30 s |
| `paths`, `catalog PROJECT` (POLL-46, POLL-10) | poll | the user's | nobody: no token | 30 s |
| `action PROJECT PLUGIN NAME ARG` (POLL-10) | poll | the user's | `plugin:<name>` | 30 s |
| `status PROJECT PLUGIN`, the change as JSON its input (POLL-44) | poll | the user's | `plugin:<name>` | 60 s |
| `suggest PLUGIN GROUP`, the setting's value its input (POLL-45) | poll | the user's | `plugin:<name>` | 60 s |
| `worker PROJECT PLUGIN SOURCE`: a source's job worker (POLL-10) | poll | the user's | `plugin:<name>` | while a want names the source |
| `agent-signed-in AGENT`, `agent-suggest AGENT`, `agent-models AGENT GROUP`, `agent-forget AGENT RUN_ID` (AGS-11, AGS-12) | agent | the user's | `agent:<name>` | 60 s |
| `agent-sign-in AGENT`: prints the link, takes the code as a `say`, then runs the after-sign-in hooks (AGS-11) | agent | the user's | `agent:<name>` | until its code came, or another sign-in |

A worker prints `{"ready": true}` once its plugin is loaded, then one line for each line it is sent (`say`). What only the
service knows of a page's job (the run's mirror, the socket a server is to listen on) it hands as JSON in the job's `input`.

- **What a job is given.** A run's job gets the run's environment with the `start`; a job without a run the executor's own,
  from the environment file, so no setting or secret of another crosses the wire (SVC-44). What a job reads of the
  configuration (a group's settings for `agent-models`, a kind's authentication for `suggest`) it works out itself, in
  its own process: the service and the driver pass names and values alone.
- **Ended with everything it started** (SVC-42). Each job has a supervisor process of its own that is a child subreaper: a
  process that leaves its parent, its group and its session is handed to that supervisor by the kernel, which therefore finds
  and kills it. This needs no systemd scope and no idle moment, which lab/034's sweep did. To find what is left, a
  supervisor reads `/proc` for its own descendants, once its job (or the one call it holds to a timeout) has ended or is to be
  killed (POLL-36). Two modules hold supervisors, and `tests/unit/test_architecture.py` lets these alone do so (SVC-82):
  `src/interfaces/driver/host/executor.py` (one for each job) and `src/interfaces/plugin/host/api.py` (`in_process`, one for
  a call within a job).
- **The run's job and time.** Only the executor counts the 60 s of the exit hooks (SBX-05). A job that ended leaves
  its processes 5 s after a SIGTERM (JOB-11), in which the gcp-vm broker sends its VM's deletion.
- **A service that restarts** loses its calls in flight and their jobs (JOB-07, JOB-08); the polling service starts its workers
  anew. The run's job and the page servers go on. A run's executor that stays away counts as gone, and its job with it (JOB-12).
- **Refused for good, or merely away** (JOB-13, JOB-14). Only the sandbox service's answer to a run's executor's `jobs` tells them apart:

  | What the executor meets | Means | It |
  |---|---|---|
  | the kind `refused`, from a sandbox service that has proven itself | its job was taken as ended (JOB-12), or the service lost its state | stops trying, kills its jobs and what they started, exits with status 1, saying why |
  | no answer, a connection that ends, no proof or a wrong one, `conflict` (JOB-10) or another kind | the service is away, or not the user's | keeps the run's job and page servers, tries again every second (JOB-08) |
  | `refused` from another service | the run is not open there yet, or no more | tries again every second (JOB-05) |

  So the sandbox service has the run open before it starts the run's executor, and a daemon that starts takes back its open and
  closing runs before it listens: else it would refuse an executor whose run goes on. A resumed run has the ID it had, so an
  executor given up before may come back to a run that is open anew. The run's job it names in `running` gives it away: the
  service looks at that before it looks for another executor (`conflict`), and refuses. For the same reason the job is killed
  without its `on_exit` hooks, which would tidy away what the resumed run now uses; what the job started still gets its
  SIGTERM, and 5 s (JOB-11). A run's process that still runs is told by its own hold (SVC-78). The user's executor has no run,
  and is never refused for good.
- **No boundary yet.** The executors run as the user until stage 4, so a job can still read the user's files, the
  service key among them (SVC-33). Its environment and its memory hold no driver token.

<a id="the-session-daemon"></a>
### The sandbox service

```
 driver (the web UI's server, run.sh)                the driver interface's sessions.py, terminal.py
      │  start · list · attach · prompt · tell · stop · remove · watch          (ops for the driver alone)
      ▼
 sandbox service   daemon.py, sessions.py          at its address (sandbox)
      │  every session: who it is (its run, its starter's project, role and branch),
      │  and a chat's conversation: its events folded, the prompts typed before its agent
      │  was ready, the question that is open, its side chats
      ▼  starts it, and is connected to by it (holder@<session>, SBX-27)
 holder.py, one per session    keeps what the process prints, takes what it is sent; on pipes (a
      │                        chat) or on a terminal of its own (a run started in a terminal)
      ▼
 the run, as a process of its own (runs.command()) ── open_run on every service it needs, then hold_run:
      │   ▲ the run's spec, once after_host_stages are     a connection as long as the process (SVC-76), on which
      │   │ done                                           the sandbox service hands it its job's output (SBX-20)
      ▼   │
 sandbox service ── the run's executor (executor@<run>, JOB-02) ── the run's job (one process; the run's agent.py and
      │             plugin.py hooks, each with its own token; their run.pass_* · put_credential · data … go
      │             back over the wire)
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

**A run that ends.** The run closes, but its job still has its `on_exit` hooks to run. So the service keeps the run's record,
marked as closing, until the job has ended or is taken as ended (JOB-12), and until then takes `jobs` and `job` from the run's
executor, and `exit_wait`, `runtime` and `register_container` from the run's agent and plugins (SVC-31); every other op about
the run is refused. A daemon that restarts meanwhile takes the closing run back with the open ones, for its executor to
connect to, but does not open it again: `hold_run` answers `not_found`. `close_run` answers once the job has ended.

**A session's holder** has the token of `holder@<session>` in its environment, which it takes out of that of the process
it starts. Its one op is `hold_session {session, end}`, a stream and the only op of a holder: `end` is the byte its output
reaches, and the first answer, `{"from": <byte>}`, says from which byte on to send it. Then the holder sends lines on that
connection, `{"o": <base64>}` for what the process prints and `{"exit": <status>}` once it has ended, and gets the events
`{"in": <base64>}`, `{"size": [rows, cols]}`, `{"eof": true}` and `{"hangup": true}`; `{"end": true}` tells it that its exit is
taken. The service keeps no process ID of a session: to stop one it has the holder hang up its process and removes the
run's container by its name; a holder that is away is told when it is back. A restarted service waits 30 s for the
holders of the sessions it keeps, and shows those sessions as running meanwhile (SBX-28).

**Page commands and servers.** The driver interface asks for them with the names of the run, the plugin and the command
(SBX-22, SBX-23), never with a command line; the ops are in the table below. A server's socket and log are in a directory of the run's in the service's own;
the answer says where the driver reaches it, `{"unix": <path>}` until stage 4, `{"host", "port"}` from then on, and the web
UI server relays to whichever it is. A server outlives a restart of the web UI server.

**The mirrors of runs that are over** (MIR-11) the run's job removes before its first hook, as the run's agent: which
runs still have a session, the run's process says with its `go`.

**What the driver asks for beside the sessions and the run**: six more ops of the driver alone, each with its wrapper in the service client.

| Op | Takes → answers |
|---|---|
| `records` | `op`, `args`: a `record.*` operation of the [storage port](#the-storage-port) with its fields, passed through as `runtime` passes the runtime port's, for the collections `run-records` and `offers` alone → the port's answer, or its error's kind and message; any other collection or operation is `refused` (SBX-17, SBX-18) |
| `sweep` | nothing → a stream: its first answer says that the caller holds the sweep, until its connection ends; a second caller meanwhile gets `conflict` (SBX-19) |
| `run_plugins` | `run` (a run's id on the services) → the names of the plugins the run started with, from the `ENABLED_PLUGINS` its `open_run` was given, or `null` where no such run is open; nothing else of the run's environment, which holds its secrets (WEB-305) |
| `page_command` | `run`, `plugin`, `name`, `arg?` → the JSON the command prints (SBX-22) |
| `page_server` | `run`, `plugin` → where the driver reaches the server, `{"unix": <path>}` (SBX-23) |
| `page_forget` | `run_id` (the RUN_ID: the run is open no more), `plugins` → a list of what failed, `<plugin>: <why>` each, empty where nothing did (SBX-25) |

**Containers tied to a session** (SBX-13..SBX-16): VS Code's and dev-server's demo. A plugin registers one with
`register_container(spec)`, from a hook or from a page command or server of the run (SVC-67);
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
         a process a plugin starts · a page command or server of a plugin · a job executor · a session's
         holder · the container, on a run socket)
   │  the service client (src/interfaces/service, layer 4: standard library only; on the host and in the
   │  image), each service's typed wrappers on the service interface's client half
   ▼  one JSON line a request, over TCP to the service's address (the container's: over the run socket)
 {"v":1,"op":"put","args":{"name":"vm-key","data":"…"},"token":"plugin:gcp-vm@<run>.<hmac>"}
   → {"ok":…}  |  {"error":{"kind":"refused","message":"plugin:gcp-vm@<run> may not call forget_run"}}
   stream:  {"ok":<snapshot>}  {"event":…}…  {"end":true}            first request on a connection: hello,
                                                                     answered with the service's proof
   ▼
 server half (src/services/interface/server, layer 3): every service daemon is built on it
   ├─ its address (loopback until stage 4) · hello · ping · ops typed, args validated before the op runs
   ├─ errors: bad_request · unknown_op · refused · not_found · conflict · too_large · timeout · failed
   ├─ callers: a token names the caller, the driver too (HMAC under the user's service key), whatever address it
   │  comes from; a run socket = container@<run>; each op declares its callers, a refusal names caller and op
   ├─ runs: open_run (id, environment, what the service needs) · hold_run (a stream) · close_run · forget_run;
   │  a run's state goes when it closes or no connection has held it for 8 to 10 s; taken back on restart, where one
   │  holds it again within 30 s
   ├─ its state: a namespace of the storage port, its open runs' records among it (SVC-37) · its working files
   │  in $HOME/.local/state/claude-sandbox/<dir>: a run's read-only directory or run socket for its container
   └─ jobs: a service hands each to the executor connected to it (a stream op of the executor's), and gets back what
      it printed and how it ended; it starts no plugin or agent code itself
```

**Finding a service.** The entry for its name in `CLAUDE_SANDBOX_SERVICES` (`sandbox=127.0.0.1:17810,poll=…`), else `127.0.0.1` and
its manifest's `port`. There is no discovery service: the names are few and fixed, and in stage 5 the variable names the
compose services. A daemon listens on the address its own name gives, and refuses one that is not loopback until
stage 4's networks take that place (SEC-96). The host services take the variable from the environment file; run.sh takes
its shell's (INST-92), so a user who moves the services sets it there too. Two users of one machine need different
ports, and so a variable of their own, until stage 5.

| Service | `port` | | Service | `port` |
|---|---|---|---|---|
| `sandbox` | 17810 | | `credproxy` | 17814 |
| `agent` | 17811 | | `delegation` | 17815 |
| `credentials` | 17812 | | `poll` | 17816 |
| `plugin-data` | 17813 | | | |

**A connection** begins with `hello {identity?, nonce?}`. The answer is `{service, v, ops, proof?}`: `ops` gives each op's `args`
(each with its `type` and whether it is `required`), whether it is a `stream`, and its `callers`; `proof` is there where the
client named an identity and a nonce. The polling service's `hello` takes `settings_dir?` and `projects_dir?` too (POLL-22).
`hello` and `ping` carry no token, every other request does.

A connection is **unproven** until it has brought a request with a valid token, whether its op is answered or refused. Neither a
`hello` that names an identity, nor a `ping`, nor a wrong token changes that, for any local user can send those. An
unproven connection ends 10 s after it was opened, busy or idle; one that is no longer unproven is never ended for being
idle, so a hold, a want or a stream lasts as long as its client (SEC-102). The client half therefore opens a connection only
when it has a request for it (SVC-85): `views.hold()` connects with its first `want`, and each `subscribe` has a connection
of its own. No op exists just to prove a connection.

**Runs.** Every service has these four ops, the driver's alone (the polling service keeps no run, so the driver opens none on it):

| Op | Takes → answers |
|---|---|
| `open_run` | `run`, `env`, and what the service needs of the run → `{dir, …}`; no process ID and no job command. Credentials: `credentials` (`[{owner, name, interval, timeout}]`), `providers` (`[{plugin, type, answers, gives}]`), and it answers `credentials`, the run's directory of them. Sandbox: `agent`, `plugins` (`[{name, sibling}]`), and `executor?`, the argv of the run's executor, which the driver interface names; without it the run gets no executor (tests) and no job. Delegation: `starter?`, the environment the run's sessions get |
| `hold_run` | `run` → a stream that holds the run open as long as the connection lasts (SVC-76); `not_found` where the run is not open (SVC-78). The sandbox service's events are the run's job's output, `{"out": <base64>}` and `{"err": <base64>}` (SBX-20) |
| `close_run` | `run` → nothing |
| `forget_run` | `run` → nothing; the agent service's: a list of what failed, `<agent>: <why>` each (AGS-12) |

The plugin data service's `runs`, for a plugin with or without a run, takes nothing and answers `{<run>: <whether it is open>}`
(DATA-13).

<a id="callers-and-their-tokens"></a>
**Callers and their tokens.** A token is the caller's identity, a `.`, and the HMAC-SHA256 of the identity under the user's
service key (`$HOME/.local/state/claude-sandbox/service.key`, SVC-29).

An op declares its callers by the names in the second column; `poll` is any plugin's or agent's code without a run, a polling
job or not.

| Identity | Caller | Who | Gets its token |
|---|---|---|---|
| `driver` | `driver` | the driver interface, for every driver and a run's process | from `driver.token` beside the key, which install.sh writes (SEC-99) |
| `executor`, `executor@<run>` | `executor` | the user's and a run's job executor | the user's: from `executor.token` beside the driver's, which install.sh writes; a run's: from the sandbox service, in its environment |
| `holder@<session>` | `holder` | a session's holder | from the sandbox service, in its environment |
| `plugin:<n>@<run>`, `agent:<n>@<run>` | `plugin`, `agent` | their code for a run | from the service with the job; the executor hands it on in the environment, the run's job its several on a descriptor |
| `plugin:<n>`, `agent:<n>` | `poll` | their code without a run | the same |
| `container@<run>` | `container` | a run's container | none yet: its run socket says who it is. From stage 4 on a token, a secret of the run |

**The proof.** On loopback another local user can take the port of a service that is down. So a client's `hello` names its
identity (not its token) and a nonce of 64 hex digits, and the service answers with `proof`: the HMAC-SHA256, in lowercase
hex, of `<service>.<nonce>`, keyed with the 64 hex digits that end that identity's token, taken as text (their 64 bytes, not
the 32 they stand for). Only a holder of the key or of that token can work it out (SEC-97). A client that gets none sends nothing more
(SEC-98). The token then goes over the connection as it is: on loopback only root can listen in. There is no TLS. What
crosses machines or containers is left to stage 4's networks, and to a later stage where one leads off the host.

**What a caller sees.** A service that is not there: tried for 10 s, then an error naming it, its address and its unit
(SVC-08). One that goes before it answers: the kind `failed`, saying the op may have been carried out, and no second try
(SVC-80). One that takes too long: `timeout` (SVC-81). What lasts (a run's hold, an executor, a holder, a driver's
stream) connects again every second. A peer whose machine is gone is noticed by TCP keepalive within 10 s (SVC-79).

### What stage 3 leaves to a later one

Nothing here changes how a service, a run or a job is found or says who it is.

| What still assumes one machine, or the user's own processes | Why | Goes |
|---|---|---|
| a service listens on loopback alone | there is no network yet that keeps others out | stage 4 (networks) |
| run sockets: the delegation service's, a route set's, `pass_socket`'s | what an agent's container reaches on the host is a file mounted into it | stage 4: a run's network, and a token of `container@<run>` |
| a page server's address is a socket's path | VS Code's container has no network (WEB-111) | stage 4: a run's network |
| the sandbox service starts holders and runs' executors as processes, in systemd scopes | there is no container per run yet; it keeps nothing of them but their token's identity | stage 4: `workload.run` |
| the user's executor, the services and the drivers are systemd units | | stage 5 (the compose file) |
| paths in requests and answers: `agent_home`, `pass_data_dir`, `pass_mount`, `data.path`, the files a catalog was read from (the polling and the credentials service look whether they changed), the login files a credential provider names and whose directory it locks | both sides see one file system | stage 4: volumes, mounted where each needs them |
| a holder writes its session's output and exit itself | it is the sandbox service's own code, in a process of its own | stage 4: the volume, or its connection |
| the service key and the token files are readable by plugin and agent code | everything runs as one user (SVC-33) | stage 4 (containers), stage 5 (secrets) |
| the polling service runs a plugin's map filter with `jq` itself | a filter is data for the core's program, held to 5 s (PLG-51), and starts nothing | stays |
| the gcp-vm broker's label for this host is made of its host name and uid | a container has a host name of its own | stage 4 |
| the web UI server looks up its own unit in its cgroup (WEB-280) | it restarts itself under systemd | stage 5 |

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
  ├─ opens the run on the services it needs and holds it open there (open_run: its id, its environment, what each needs:
  │  the credentials service the timed credentials and token providers the catalog declares); mounts the
  │  credentials service's run directory at /run/credentials (ro)
  ├─ the host stage: the run's job, under the run's executor (one Python process, no shell, alive until the container is
  │  gone or the run is no longer held open; the on_exit hooks run then, or within 5 s of a HUP/INT/TERM, PLG-41)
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

What the driver asks of an agent goes to the agent service, whose jobs run what the manifest declares (AGS-11, AGS-12). Its
ops of the driver alone, beside the runs' four:

| Op | Takes → answers |
|---|---|
| `signed_in` | `agent` → `true` or `false` |
| `sign_in` | `agent` → the link it prints, a text |
| `sign_in_code` | `agent`, `code` → once signed in, what failed of the after-sign-in hooks, a text (empty: nothing) |
| `suggest` | `agent` → the JSON object it prints |
| `models` | `agent`, `group` → `{agent, models: [{id, name}]}`, or `{agent, error}` |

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
| `on_start`, `after_host_stages`, `on_exit` | in the run's job (one process per run, under the run's executor); handed `run` |
| `credential(name, interval, mint, timeout)` | a timed credential: `mint(run)` as a job for the credentials service, first after the host stages, then every `interval` seconds (CRED-06) |
| `source(name, interval, fn, timeout)`, `action(name, fn)` | in the polling service, a source's calls one at a time in its source's job worker, each action a job; handed `view` |
| `events(source, fn)` | in the polling service, in that source's job worker, after each of its calls that answers where a previous result exists: `fn(previous, current)`, the source's last two results as it returned them, previous kept across a new catalog; with no previous (a restart, a first poll, a new source) no call, that answer a baseline with no events (POLL-40, POLL-41, PLG-69), returns `[{name, branch, fields}]`; the names its manifest declares for the source alone are sent (POLL-42) |
| `map(jq)` | by the view's composer, over lower-priority plugins' items |
| `command`, `server`, `on_status` | as jobs: a page command or server by the run's executor, with its token as `plugin:<name>@<run>` (SVC-67), for the services' helpers below; a status command by the user's executor, for the polling service (POLL-44) |
| `provide_token(type, mint, gives?, answers=…)` | through the token interface: a job of the credentials service per mint, its answer reused for the time it gives (CRED-11, CRED-12) |
| `provide(name, fn)` | an operation its manifest declares (the github plugin's `forge.create-branch`, `forge.merge`; PLG-55, PLG-68), registered as the plugin's action of that name: run by the polling service when the driver asks `views.provided` (see [The provider interface](#the-provider-interface)) |

`run` offers, each a call of the service that owns it on the service interface as `plugin:<name>@<run>`:

| Service | Helpers |
|---|---|
| sandbox | `pass_env`, `pass_value`, `pass_mount`, `pass_data_dir` (the project's data directory, which the sandbox service names, makes where missing and mounts: no host path from the hook, SBX-09), `pass_feature`, `pass_port`, `pass_build_arg`, `pass_socket` (a listening socket, which the helper makes in a directory the sandbox service makes and mounts read-only, SBX-06), `sibling_pass`, `plugin_siblings`, `plugin_spec`, `workspace_mirror`, `runtime(op, args)` (an operation of the [runtime port](#the-runtime-port), SBX-11, SBX-12), `register_container(spec)` (a container tied to the run's session, which the sandbox service removes, SBX-13, SBX-14) |
| credentials | `put_credential(name, data)`, `remove_credential(name)` (CRED-02, CRED-03), `token`, `has_token` |
| plugin data | `data.put`, `data.get`, `data.list`, `data.remove`, `data.append` (DATA-02, DATA-03), `data.runs` (which of the plugin's runs are open, DATA-13), `data.path` (a working copy of the entry for a host program that reads a file, DATA-04) |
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
| `after_sign_in` | in the sign-in's job, for the agent service, after a sign-in on the dashboard (AGS-11) |
| `forget_run` | in a job for the agent service (AGS-12), once a run is deleted for good (at its last session's delete, or by the sweep for a kept run); handed its RUN_ID |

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
      provider job (the run's executor's) ── a refreshed user login → the agent service writes it (AGS-08)
```

A route set lives from its run's `serve` until `stop` or the run's close; its `${VAR}`s and proxy variables come
from the run's environment handed with `serve` (CPX-02). `auth.credential` is read by the proxy itself from the
authentication file for each request (UPX-29); only `auth.provider` is plugin or agent code, and runs as a job.

**The lock of a refreshed login.** The provider holds it, the agent service never takes it (AGS-08, AGS-13):

```
 provider job (as agent:<name>@<run>)                       agent service
   │ the login lapses: lock (flock) on the login file's directory, waiting for another provider that has it
   │ read the file again: refreshed meanwhile? then use that, and let go
   │ refresh it at the login's server
   │ ── agent_login_put {path, key, value, entry?} ──────►  │ writes the file, one write at a time, taking no lock
   │ ◄──────────────────────────────────────────── done ──  │ of the directory's, nor looking whether it is held
   ▼ let go: closing the descriptor, or the job's end
```

A lock cannot be handed over TCP, and need not be: the service writes at the word of the caller that holds it. Letting go
before the write would not do, since the next provider would read the old login and spend its refresh token a second time.
Nobody waits in a circle: a provider waits only for another provider, the service for none, and a provider that hangs is killed
after 30 s, its lock going with it (CPX-04). `agent_login_put` has no other caller; one there may be later takes the lock first.

Route keys: `allowMethods`, `allowPaths`, `auth.credential` \| `auth.provider` + `auth.options`, `stream`, `brief` and `containers`.

## The polling service

```
 web UI server ───────┐  driver interface `views` (the driver alone):
 orchestrator driver ─┘  hello · get · subscribe · want · refresh · action · status · suggest   (the service interface's wire)
                         provided(project, name, arg): the one enabled provider's action (PLG-58)
                         subscribe streams the view and, beside it, the project's events {name, branch, fields}
          ▼
 polling service (L3, a systemd user unit)   at its address (poll)
   cache per project (memory) · schedule: min(interval, open wants) · compose.py: priority → map
          │ jobs of the user's executor (JOB-01), each in a session of its own:
          │   catalog P, action P PLUGIN NAME ARG, status, suggest: a short-lived job each
          │   worker P PLUGIN NAME: one long-lived job worker per source of a project with open wants,
          │     its calls one at a time · a timeout kills that worker alone
          │   after a new catalog, old workers finish their running call and end
          │   leftover processes looked for by the job's supervisor only when a job or worker ends or is killed (POLL-36)
          │   a source with an events function: after a call that answers, fn(previous, current) in the same
          │     worker; previous kept in memory across a new catalog (none after a restart or a first poll: no call);
          │     its events, those its manifest declares alone, sent once to the project's subscribers
          ▼
 views.py job: paths · catalog P · worker P PLUGIN NAME · action P PLUGIN NAME ARG · status P PLUGIN · suggest PLUGIN GROUP
          ▼
 plugin.py  (supervised by in_process; as plugin:<name>: view.token → credentials, view.data → plugin data)
```

| Op of stage 3 | Takes → answers |
|---|---|
| `status` | `project`, `run_id`, `session`, `url`, `status`, `before` → nothing, once each status command has run (POLL-44) |
| `suggest` | `plugin`, `group`, `value` (the setting's value, a JSON text) → the JSON object the plugin's program prints (POLL-45) |

**Before it knows its paths.** Which directories hold the projects and the settings is the driver interface's to say, so the
service asks with a job, `paths`, and that needs the user's executor, which connects to the service. So the service listens
first and asks then: it answers `hello`, `ping`, `jobs` and `job` at once, and holds each request that needs its directories
until it has them (POLL-46). With no executor for 10 s, or a `paths` that fails, it answers those `failed` with why, goes on,
and asks again with the next one or as an executor connects (POLL-47). A client of another settings directory is refused at its
`hello` where the service knows its own, else at its first request held (POLL-22).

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
and this port; (2) the [storage port](#the-storage-port) for the services' state; (3) the services over TCP, with no process IDs between them, and plugin and agent code under job executors;
(4) networks, volumes and secrets, and containers per run; (5) the images and the compose file. The first stage builds
none of the terms below, and the stage that does uses these names and meanings:

| Term | Means | Operations | Stage |
|---|---|---|---|
| **watch** | the workloads that carry some labels as they change: a snapshot, then each change with its exit status, so that a service learns of an end without a process ID | `workload.watch` | 4 |
| **network** | a named group of workloads that reach each other by name, and whether it leads out; no subnet, bridge or driver in its terms | `network.create`, `network.list`, `network.remove`; a workload's `networks` | 4 |
| **volume** | named storage that outlives a workload, mounted whole or by a path in it | `volume.create`, `volume.list`, `volume.remove`; a mount's `source` `{volume, path}` | 4 |
| **secret** | named values a workload gets as read-only files, replaced while it runs | `secret.put`, `secret.remove`; a mount's `source` `{secret}` | 4 |

`workload.watch` was planned for stage 3 and moves to stage 4: until runs and sessions are workloads there is nothing
for a service to watch, and in stage 3 a connection held open says the same (SVC-76, SBX-27; lab/033 saw an end that way
within 0.03 s). Stage 4 needs it for what holds no connection: a container that hangs, or one that never came up.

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
| each but poll | `runs` (run) | record | an open run: its environment and arguments, and what the service keeps of it (sandbox: its spec and how far its job is; agent: what plugins and agent said; credentials: owners and deadlines; credproxy: its route sets; delegation: what its socket serves) | `<dir>/runs/<run>/run.json` |
| sandbox | `sessions` (session) | record | who a session is | `sessions/<session>/meta.json` |
| | `conversations` (session) | blob | what is known of it, a chat's conversation folded: replaced whole | `sessions/<session>/state.json` |
| | `output` (session) | log | what its process printed; its holder alone appends | `sessions/<session>/out` |
| | `exits` (session) | record | how the process its holder started ended; its holder puts it | `sessions/<session>/exit` |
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
| a run's sockets: `pass_socket`'s, the delegation service's, a route set's with its `routes` list | `sessions/runs/<run>/sockets/`, `delegation/run-<run>/`, `credproxy/runs/<run>/<set>/` | mounted into containers, made anew from the run's record (`pass_socket`'s: by the run's job) | stage 4 (networks) |
| a run's credentials | `credentials/runs/<run>/credentials/` | secrets with a lifetime, mounted | stage 4 (secrets) |
| an agent's home copies, a project's data directory, the vs-code plugin's data directory, a run's mirror | `agent/homes/<agent>/<RUN_ID>/`, `~/.local/share/claude-sandbox/{data,vscode}/`, `~/.agent-workspaces/` | file trees mounted into containers | stage 4 (volumes) |
| the working copy `data.path` answers | `plugin-data/runs/<run>/files/<plugin>/`, `plugin-data/files/<plugin>/` | ssh reads its keys and known hosts by a file's path | stage 4: a plugin's program in a container of its own makes its file itself, and the op goes |
| a holder's own log | `sessions/<session>/log` | its standard error, a descriptor | stage 4 (its container's log) |
| the image build's lock | `${XDG_STATE_HOME:-~/.local/state}/claude-sandbox/build.lock` | a lock the kernel holds for a process; the runtime side's, not a service's | stage 4: run containers share no file |
| a run's starter's environment | a file in `/tmp`, for as long as the run's process | handed within the run's process tree | stage 4 |
| a page server's socket and log | `sessions/runs/<run>/pages/<plugin>/` | no state; the socket is mounted into VS Code's container, and the web UI server reaches it by its path | stage 4 (a run's network) |
| the user's agent login file | `~/.claude/.credentials.json` | the user's own; the agent's CLI reads and locks it by its path; its credential providers read it there and lock its directory (AGS-13) | stage 5: how the agent service's container reaches it is open |
| the settings, `auth.json` and `auth-files/` | `~/.config/claude-sandbox/` | configuration the user edits | stays |
| the environment file, the service key, the driver's and the user's executor's token, the units | `~/.config/…`, `service.key`, `driver.token`, `executor.token` | install.sh's | stage 5 (secrets of the stack) |

What a service keeps in memory alone stays there: the polling service's views, the credentials service's and the credential proxy's reused tokens.

### Not neutral yet: what is kept

None of the port's terms names a file system. Some of what is kept still names this host:

| What | Why | Goes |
|---|---|---|
| a holder's `output` and `exits`, which it writes itself | the holder uses the sandbox service's namespace from a process of its own | stage 4 decides: the namespace's volume in the run's container, or the holder's connection |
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
| gcp-vm broker | `plugins/gcp-vm/host/broker.py`, one per run, a child of the run's job, which it knows gone by the end of its standard input (VM-81): its socket from `run.pass_socket` and its token on inherited descriptors; which other run has a broker, and whether its chip still counts, it and the source tell from `data.runs()` and the run's entry `broker.json`, which the run's job removes where the broker is gone (VM-72, VM-83); its keys, known hosts and log in plugin data, the agent's key via `put_credential` / `remove_credential` |
| VPN services (NetBird, AnyConnect) | `plugins/vpn`: the host mints NetBird's setup key and logs in to AnyConnect (`openconnect --authenticate`), handing the container a key or a cookie in `/run/credentials`; the container's `openconnect` routes only the split networks |
| dev-server's and gcp-vm's web UI items | entries of the run in the plugin data service, read back by their sources (DATA-09) |
