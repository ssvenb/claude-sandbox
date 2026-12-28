# Architecture of claude-sandbox

How the sandbox is built. What it must do is in [REQUIREMENTS.md](REQUIREMENTS.md); how to start, in [README.md](../README.md).
[tests/unit/test_architecture.py](../tests/unit/test_architecture.py) and [tests/unit/test_manifests.py](../tests/unit/test_manifests.py) hold the code to these rules.

It describes the sandbox as it is once [stage 5](#stage-5) of the restructuring is built. Until then the table of [its steps](#the-steps-of-stage-5) says what still
lies on the host; the sections on stage 4 say how that stage was built. What stage 6 makes of it is in [its own section](#stage-6).

## Rules

**Core and extensions**
1. **The core is plugin-agnostic** (`src/`, `drivers/`, `agents/`, `run.sh`, `Dockerfile`, `web/`). It starts a run with no plugin at all, and reads, runs or names nothing of a plugin's.
2. **Plugins are independent of each other.** They share only core mechanisms; `priority` orders stages but is not a dependency, so a manifest has no `requires`, `provides` or `conflicts`.
3. **Adding a plugin, agent or driver changes nothing in the kernel** (`plugins/<name>/`, `agents/<name>/`, `drivers/<name>/`). The kernel changes only for a mechanism every plugin or agent may use.
4. **The core and the installers are driver-agnostic** (`src/`, `install.sh`, `install-host.sh`). They install what each `driver.json` declares, in one place for all drivers.
5. **What several plugins need belongs to the core.** The core can provide shared variables to every stage when several plugins use them; it declares them itself (`src/interfaces/driver/host/kernel.json`, `STAGE_ENV` in `tests/unit/test_architecture.py`).
6. **Plugins and agents do not talk through variables.** Each reads only its own variables, the core's, and the machine's.

**Layers** (see [Layers](#layers))

7. **A layer uses only the one below it**, with the one exception of rule 10. Layer 5 reaches a service through layer 4's service client; layer 3 alone uses layer 2, and layer 2 alone layer 1. `tests/unit/test_architecture.py` checks it (SVC-68).
8. **Components of one layer do not use each other.** No service calls another (SVC-01). Two layers have a base, which is no component of them: layer 3 the service interface's server half and wire (`src/services/interface`), which every service is built on; layer 4 the service client (`src/interfaces/service`), which the plugin and the agent interface are built on and through which a plugin, an agent and the driver interface reach any service.
9. **The sandbox service's ops are told apart by their callers.** Its run helpers (`pass_*`, `sibling_pass`, `workspace_mirror`, `runtime`, `register_container`, `start_process`, …) are for a run's plugins and agent; its sessions and runs (`open_run`, start, attach, stop, …) are the driver interface's alone (each op declares its callers, SVC-27).
10. **A plugin or an agent uses its interface and what that may use; a driver uses the driver interface alone.** The one exception: `run.sh` (`drivers/cli/main.py`) starts the runtime port's program `src/orchestration/host/stack.py token`, as install.sh starts it, and reads its token from what that prints. It can prove itself to no service before it has the token, so no op of a service can give it, and the Docker adapter alone opens the broker's socket (rule 28, SVC-88). It starts the program and imports nothing of it (SVC-68).
11. **`src/common` is beside the layers.** Every layer may use it; it uses nothing.
12. **Host and container sides are apart** (`host/`, `container/`). The image copies only `container/`, with one exception: the client half of the service interface, which has no sides (`__init__.py`, `wire.py`, `sealed.py` and `connection.py` of `src/services/interface`), since a container's client is the same as every other (SVC-47, SVC-86).
13. **A driver reads no manifest and runs no plugin or agent code.** It asks the driver interface, whose part a driver's or a run's process imports loads no `plugin.py` or `agent.py` and starts no program of theirs either: that code runs in the [job executors](#jobs-and-their-executors) alone (SVC-83, SEC-81).
14. **New code goes where its kind lives** ([table](#where-new-code-goes)).

"Uses" means an import, a path into another component, a call of its shell function, or a read of its variable. A comment may name anything.

**Host processes and sessions**

15. **What runs without a run takes its environment from one file** (the web UI server, the orchestrator driver, the sweep and the user's executor): the environment file, a secret of the stack that install.sh hands to root's program. A missing, linked or foreign-owned file stops them; neither systemd nor compose ever reads it. A service's environment is the compose file's.
16. **A session's conversation lives in the sandbox service** (the session daemon); drivers keep none of it.
17. **A run's processes live in containers of the run's own**: the run's container (the session's holder and under it the run's process) and the run's executor's container (its job and its other jobs). No service and no driver starts a process for a run, and the end of a service's container ends none of them (SVC-38, SBX-32).
18. **One run, one session.**
19. **Stopping belongs to the daemon**, through the runtime port.
20. **The session daemon is agent-agnostic.** It knows only the events in `chat-wire.mjs`.

**Plugins and agents**

21. **A plugin's host side is `plugin.py` alone, an agent's `agent.py` alone.** A plugin with `host.sh` or `web.sh`, or an agent with `home.sh`, `host.sh`, `after-sign-in.sh` or `forget-run.sh`, is refused.
22. **What a plugin has for the agent goes through the agent service** (`src/services/agent`).
23. **Long-lived credentials never enter the container.** Short-lived tokens are minted on the host and mounted read-only (`/run/credentials`, a secret of the runtime port); the credentials service alone writes them, a plugin puts, removes or declares them. The one deliberate exception is the vpn plugin's AnyConnect session cookie, which the server may keep valid beyond 24 hours (SEC-79); the login it comes from stays on the host.
24. **A plugin gets another's tokens only through the token interface**, which names neither plugin; with no provider it goes on without.
25. **Plugin files are root-owned and read-only in the image** (`/opt/plugins`; `bin/` 555, the rest 444). They are guardrails, not a boundary.
26. **Never set an agent's `userEmail` to an address you don't control.**

**Services**

27. **The polling service is the one place a project's sources run** (`src/services/poll`). It knows no plugin.
28. **The broker takes typed operations, never a `docker` command line** (`src/broker`). Its clients are the runtime port's Docker adapter (layer 2), in the sandbox service's container, and, on the stack's own socket, install.sh, through that adapter, and run.sh, which gets its token there by a program of the port's that it starts (rule 10), through that adapter too (SEC-123, SEC-125, SVC-88). It builds every option of a network or a mount itself and reads back what it made (SEC-105).
29. **Secrets never appear on a command line.** Container env goes in the API body or on stdin; a caller's token in the environment, on an inherited descriptor, on an executor's connection or in a secret of the runtime port (SVC-32), and never goes to a service.
30. **The web driver has its own three layers** (`drivers/web`: `api/` → `domain/` → `infra/`). Modules are referenced by module name, and `async` stays at the edge.
31. **Container scripts use the standard library only.** Host code runs in the uv environment (`pyproject.toml`, `uv.lock`).
32. **The host is Python; only the installation is bash.** `install.sh`, `install-host.sh` and what they run (a driver's `setup.sh`, `configure-build-cache.sh`) are bash; the launcher `run.sh` and `drivers/web/serve.sh`, a developer's way to start a web UI server from a checkout, are POSIX `sh` that start Python; nothing else on the host is a shell script. A [migration script](#migrations) is Python, on its standard library alone, while there is one. The agent's image may have either.

**The services** (see [The service interface](#the-service-interface))

33. **Every service is one daemon per user in one container of the stack, on the service interface** (`src/services/<name>/`, its port and command in `service.json`): one wire over TCP, one set of error kinds, every caller named by its key, runs opened and closed by the driver interface. No gateway stands in front of them. Root's compose file alone defines the stack ([the stack](#the-stack)).
34. **A service alone writes what it keeps.** Its state is in a namespace of its own of the [storage port](#the-storage-port), which no other service opens; its working files are in its directory of [the stack's volume](#the-stacks-volume) (`$HOME/.local/state/claude-sandbox/<dir>` in its container), which no other container mounts, but for the agents' home copies, volumes that the sandbox service has mounted too, since it alone can have removed what another user of a container wrote (SBX-47). Everyone else asks it through the service client: the runs' records the sandbox service, a run's credentials the credentials service, the web UI's items and a plugin's private state the plugin data service, an agent's home copies and the user's agent login the agent service. What a plugin's container works in is a volume the sandbox service hands it (SBX-37). `tests/unit/test_architecture.py` checks it (SVC-51): a guardrail, like rule 25, not OS isolation.
35. **Plugin and agent code runs only as a job, under a job executor, never under a service or a driver**: one process per call (a run's hooks: one per run; a polling source's calls: one long-lived job worker per source, its calls one at a time), in a session of its own, killed at its timeout with all it started. A service names a job's kind and arguments; the driver interface alone knows the command (SVC-41, JOB-09). A service still knows no plugin.

**The runtime** (see [The runtime port](#the-runtime-port))

36. **The runtime port's terms name no product.** Docker is known to its Docker adapter and the broker alone (RTM-01, RTM-06). A term that cannot be neutral yet is [listed](#not-neutral-yet), with the stage that removes it.
37. **A container a plugin starts beside the sandbox is tied to its run's session** (`register_container`, `start_process`). The sandbox service removes it once the session ends (SBX-13, SBX-14); the plugin has no removal of its own.

**The storage** (see [The storage port](#the-storage-port))

38. **A service reaches its state through the storage port alone, and assumes no local directory for it.** What is no state (sockets, trees mounted into containers, short-lived credentials, the user's settings) [stays out of the port](#what-stays-out-of-the-port), and each such file is listed there with the stage that takes it (STO-01, STO-14).
39. **The storage port's terms name no file system.** Paths, modes, renames and locks are known to its file backend alone (layer 1); an item is named by its collection and its key.
40. **A driver and the driver interface keep no state of their own.** What they keep is a record of the sandbox service (SBX-17), its content theirs to understand.

**The network** (see [The service interface](#the-service-interface))

41. **A service is found by its name and nothing else.** Its address comes from `CLAUDE_SANDBOX_SERVICES` or its manifest, and only the service interface looks it up (SVC-71, SVC-84). No caller names a port, a path or a socket of a service, and none assumes that it is on the same machine.
42. **A caller is its key, never its address or its network.** A driver has one too, and run.sh gets it from the Docker broker, which knows the user by the kernel's word (SEC-125). Networks decide only who can reach a service (SEC-103).
43. **No process ID crosses from one component to another.** A run, a session and an executor are known by their ID, and live while they hold a connection open (SVC-76, SBX-27, JOB-05, SVC-82) and their container runs (SBX-34). Within one process tree its own supervisor may look for its descendants and signal them: that ID never leaves the tree ([jobs](#jobs-and-their-executors)).
44. **The service key is the services' and root's program's alone.** Everyone else is handed a token, or, a driver and the user's executor, reads its own (SEC-101, SEC-124).

**Containers** (see [the stack](#the-stack) and [the runs' networks](#the-runs-networks))

45. **No host path, unix socket, published port or process ID crosses a container's boundary.** A container gets files as a volume or a secret of the runtime port, reaches a service over a network with its own key, and is known by its name (SVC-88, RTM-19). The exceptions are the stack's alone, and root's compose file and program make them: the broker's socket in the sandbox service's container and no other (SEC-111), what the user's executor has [mounted of the home](#what-the-users-executor-has-mounted) and no other (SEC-129), and the few ports of STK-10.
46. **One network, one kind of client.** Who may reach a service is decided by the networks its container is on: a run's own, its agent's, one for each container beside it ([networks](#the-runs-networks)). No container of a run shares a network with another run's (NET-05).
47. **Nobody but install.sh and the user's executor opens the user's own files.** A run gets what it needs of them in its plan, a service by a job, a driver through the sandbox service (USR-01..USR-05, USR-19).
48. **A token proves, it never travels.** Client and service each prove that they hold it in a TLS 1.3 handshake, and everything after it is encrypted (SEC-97, SEC-104), on every network, loopback included.
49. **What the sandbox keeps is in the stack's volume, its keys in root's directory, and nothing of either in the user's home** (STK-21, STK-29).

## Layers

```
 implementations (outside the layers), each on layer 5 alone:
   drivers/cli: run.sh, a thin client on the host  ·  drivers/web, in a container behind the web server: its own api/ → domain/ → infra/
   drivers/orchestrator, in a container: what the orchestrators' tools do, and the events' triggers  ·  the sweep's container
                               │ a driver uses L5 only
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L5  DRIVER INTERFACE        src/interfaces/driver/{host,container}                 composition root           ║
 ║     config: system · groups · roles · projects · scopes → resolved settings                                   ║
 ║     (auth.json in the same settings directory: its secrets read by the token providers and the proxy)         ║
 ║     which plugins and which agent run  →  their stages, in order  →  a run's sandbox                          ║
 ║     runs: start · resume · remove · the same as a process of its own                                          ║
 ║     a run's record: branch, target, project, role, parent (kept by the sandbox service); kept, marked deleted,║
 ║     while an open item is listed on its branch or a child is kept · sweep_deleted_runs (the sweep's container)║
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
 ║     the container side · a run's helpers (pass_* · runtime · start_process · put_credential · …)              ║
 ╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
                               │ the wire: TLS 1.3 over TCP to a service's address, its key made from the caller's token
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L3  SERVICES      src/services/<name>/{host,container}/ · one daemon per user each, in a container of its own ║
 ║                   (service.json, the compose file) · no service calls another · no gateway in front of them   ║
 ║                                                                                                               ║
 ║   service interface   src/services/interface/{server,wire.py}   the base of layer 3, not a service            ║
 ║     server/  its port · lifecycle · the handshake · hello · ping · typed ops, streams and tunnels with        ║
 ║              validated args · one set of error kinds · callers by their key, each op declaring its callers ·  ║
 ║              open_run / hold_run / close_run / forget_run (a run held by no connection is closed) · its state ║
 ║              in a namespace (L2) · a run's volumes and secrets for its container · the jobs it has            ║
 ║              for the executors connected to it                                                                ║
 ║     wire     {"v":2,"op","args"} → {"ok"} | {"error":{kind,message}}; streams: {"ok":snapshot},               ║
 ║              {"event"}…, {"end":true}; hello first; JSON alone, language-neutral                              ║
 ║                                                                                                               ║
 ║   sandbox       (the session daemon) every session and its conversation · a run's host stage: its hooks as    ║
 ║                 the run's job · pass_* · pages' code · runtime · tied containers · a run's containers,        ║
 ║                 networks and image · the runs' records, for the driver interface                              ║
 ║   agent         plugins say, the agent gets (auth provided, home handed) · per-run home copies · the user's   ║
 ║                 agent login file (AGS-08) · the agents' sign-in, suggestions, models and forget-run hooks     ║
 ║   credentials   put · remove · timed mints as jobs · token providers as jobs, cached · /run/credentials (ro)  ║
 ║   plugin data   the web UI's items · a plugin's private state (keys, known hosts, pids, logs, caches), per    ║
 ║                 run or per plugin                                                                             ║
 ║   credproxy     serve(routes) · stop: a route set per run; its data plane stays HTTP; providers as jobs       ║
 ║   delegation    the orchestrator runs' requests · a request's shape checked, handed to the orchestrator       ║
 ║                 driver, answered with its answer                                                              ║
 ║   poll          views: get · subscribe · want · refresh · action · status · suggest; a job worker per source  ║
 ╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
                               │ ONLY L3 uses L2
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L2  RUNTIME PORT            src/orchestration/{host,container}/                                               ║
 ║     host/       runtime.py: the port: workloads, networks, volumes, secrets, images → docker.py: its adapter ·║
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
 ║                  {"v":1,"op":…} API · the stack: root's compose file, up · restart · status                   ║
 ║              Files, the one storage backend: src/storage/   in the process that asks · where each item lies,  ║
 ║                  its mode, its replacement in one step                                                        ║
 ╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
                 ▼                                             ▼
           Docker daemon              the stack's volume, at $HOME/.local/state/claude-sandbox in a service's container

 beside the layers:  src/common   host/: where the checkout is · a refusal (Die) · a line said (say)
                                  · a warning (warn) · the diagnostics logger (get_logger)
                                  container/: output.sh, warn and die for the container's shell
                                  every layer may use it; it uses nothing
```

What a service and its callers both need (the wire, a contract, names, limits) belongs to the service, in
layer 3; the service client imports it from there, and no service imports the client. What runs in a
caller's process (a wrapper, a hook's helper, a provider's `core`, the exit hooks a run's job keeps) is
layer 4's or above. A service reaches code of a higher layer only as a job it names
(rule 35) or as the command of a run's container and of its executor's, which the driver interface names, and a caller code of a service only over the wire.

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
| something that must know whether a run or a session lives | the service it is open on, or `data.runs()`; for a container, `workload.watch`; never a process ID |
| a file a container is handed | a secret or a volume of the runtime port, named by the service whose it is ([volumes and secrets](#volumes-and-secrets-on-docker)); never a path |
| something a container has to reach | an op of a service on that container's network, or a tunnel (SVC-87); never a socket or a published port |
| something a service needs of the user's own files | a job of the user's executor ([jobs](#jobs-and-their-executors)) |
| something a driver shows or saves of the settings | the job `settings`, asked for with the sandbox service's op of that name (USR-19); never a file the driver opens |
| a directory of the user's that the user's executor is to see | a manifest's `hostFiles` or `userFiles`, or a setting they read, from which install.sh works out [what is mounted](#what-the-users-executor-has-mounted); never a mount of its own in the compose file |
| something the user says about the stack itself (where the web UI is published, say) | a flag of install.sh and an option of `stack.up` that root's program checks (STK-28, SEC-122) |
| a driver that keeps running | a container of the compose file's template (STK-30), and its version; the web pages: the web server's image (STK-34), never a driver's |
| a host program a plugin or an agent needs | a Debian package in its manifest's `hostPackages`, which the host image gets (STK-05) |
| a file of the user's a plugin's or an agent's hook reads | its manifest's `hostFiles`, which the run's plan carries (USR-03); one several plugins need, with an authentication's type: the core's `kernel.json` (USR-11) |
| a file of the user's own agent (its config directory, its login) that the agent's code has copied, read under a lock or written | the agent's manifest's `userFiles`, and in its `writes` what may be written (USR-17, AGS-14, AGS-15); it is in no plan |
| what a hook has to know of the host: a device, its name | `runtime.info` (RTM-05); `SANDBOX_HOST_NAME` of the plan (USR-10); never a look at the host itself |
| a program of a plugin's that outlives its hook | `run.start_process`: a container of its own (SBX-38) |
| a service's container, its mounts or networks | the compose file's template ([the stack](#the-stack)), and its version |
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
| a program or a file that only an older installation needs: a unit to remove, a directory to move | the [migration script](#migrations) of the repository's root; never install.sh, install-host.sh, a service or a driver |
| a new way to start runs | `drivers/<name>/`; as a client of the sandbox service, with arguments and an environment, never a plan |

### Host processes

```
 HOST, as the user                              HOST, as root
 run.sh, while a command of it runs             claude-sandbox-broker (socket-activated)
 install.sh, while it runs                      claude-sandbox-stack.service
   │                                              └─ stack.py: the compose file's containers, up at boot
   │ TLS to 127.0.0.1:17810,                    /var/lib/claude-sandbox/<uid>: the keys, the options, the environment file
   │ the sandbox service's published port          ▲
   │ ─── stack.token, stack.up ───────────────────►│ /run/claude-sandbox-host/stack.sock
   ▼                                               ▼
 ═══ containers of the stack (compose project claude-sandbox) ═══════════════════════════════════════════════════
   sandbox · agent · credentials · plugin-data · credproxy · delegation · poll       one container each
   web-server (the pages, at the web UI's published port) → web (the web driver) · orchestrator · sweep    the last three with the driver's token
   sign-in (oauth2-proxy), with --sign-in alone: then this one has the web UI's published port, in front of web-server
   user-executor                                                                     the one that sees the user's own files
   │ sandbox alone has the broker's socket, and starts for each run, on the run's networks:
   ▼
 ═══ containers of a run (not in the compose file: a service's re-creation ends none) ═══════════════════════════
   the run's container         holder, and under it the run's process               image claude-sandbox-host
   its executor's container    the run's job, mints, providers, page commands        image claude-sandbox-host
   a plugin's process          gcp-vm's broker                                      image claude-sandbox-host
   the agent's container       sandbox-<RUN_ID>                                      image claude-agent:…
   containers beside it        dev-server's demo · VS Code                           theirs
```

No systemd unit is the user's any more: no user unit, no timer, no lingering (INST-158). The sweep's container sweeps once an hour and as `run.sh --sweep-runs` asks (`sweep_deleted_runs`: for each project a kept run
names, poll's refresh; each kept run with no open item on its branch and no kept child forgotten on every service; a project whose refresh failed skipped). A client never starts a service (SVC-08).

**One step.** The sandbox service is the one service that starts processes for a run: in a container it can start none on the host. So it, the holders, the runs' processes, their executors and the networks all of these
meet on moved together, in the second step of part 4.3b2: a run's container could not have reached a sandbox service that listens on the host's loopback, nor would a service in a container have found an executor to start.

<a id="the-stack"></a>
### The stack

One compose project, `claude-sandbox`, from `/etc/claude-sandbox/compose.yml` (root's, 0644), which install-host.sh renders
from its template (`src/broker/compose.yml`, beside root's `stack.py`) for the one user whom the broker serves.
`SANDBOX_COMPOSE_DIR` has install-host.sh write it to another directory, for the installers' tests alone: neither the broker nor `stack.py` goes by it (SEC-108).

The template has a line of its own, `x-claude-sandbox-version: <integer>`, which the rendered file keeps: its version, raised with each change of
the template (STK-09); `tests/unit/test_architecture.py` holds each container of it to a list of keys and values, so that whatever is not listed fails (STK-14). Its containers are keyed by their names of SVC-71 (`agent`, `plugin-data`, …) and of STK-30 (`web`, `orchestrator`, `sweep`, `user-executor`), each runs the image `claude-sandbox-host`, and all
are on its network `services`; but `web-server` and `sign-in` run [images of their own](#the-web-servers-image) and are on none but [the web UI's networks](#the-web-uis-container). What the user may say about it, [the options](#the-stacks-options), root's program writes into a second file beside it, `/run/claude-sandbox-stack/options.yml`.

| | |
|---|---|
| **Starts** | `claude-sandbox-stack.service` (`Type=oneshot`, `RemainAfterExit`) runs root's own copy, `python3 -I <broker dir>/stack.py up` (`/usr/local/lib/claude-sandbox`), once Docker runs, at each boot, without a login (lab/035). It needs Docker's compose plugin, which install-host.sh installs where it is missing (the package `docker-compose-plugin`, INST-08, INST-11). `restart: unless-stopped` brings back one that crashed |
| **Restart and update without the `docker` group** | `./install.sh` builds the host image through the broker as the user, then asks it for `stack.up`; `stack.restart` makes one container anew. Both run root's `stack.py` on root's file and take a container's name and [the stack's options](#the-stacks-options) at most (SEC-108), on a socket of their own that no container has (SEC-123) |
| **A change of the stack itself** (a service, a mount, a network) | needs `sudo ./install-host.sh --user NAME` again: `./install.sh` compares the template's version with `stack.status` and says so (STK-09) |
| **Image** | [`claude-sandbox-host`](#the-host-image). The services, the drivers, the user's executor and a run's own containers run it, and nothing mounts the checkout, so an edit takes effect with the next `./install.sh` (STK-07). The web server's is [another](#the-web-servers-image), and the sign-in's is oauth2-proxy's official one, named by its digest in the template and fetched by `stack.py` in `stack.up` before anything changes, never at a boot (STK-35) |
| **Order** | the other services `depends_on` the sandbox service's container: whenever the stack is brought up it starts first, so that it can connect the others to the open runs' networks (NET-06) well within the 90 s they keep a run that nobody holds (SVC-37). The stack's unit comes after `claude-sandbox-broker.socket`, whose directory the sandbox service has mounted |
| **What makes a container anew** (STK-06) | its image's ID, its definition, or one of the two labels `stack.py` fills in: the log level that the environment file asks for (`claude-sandbox.log`, SVC-07), and a digest of what the container has mounted, each secret's digest and each directory's or file's inode (`claude-sandbox.mounted`). Compose compares them with those the container was made with. So a new service key or a replaced directory takes effect with the next `up` whichever attempt mounted it, also after one that failed or a `restart` between; the digest gives nothing of the key away. And a container that was down as a network of its went, a run's that is over, could never start again, since Docker looks for the network: `up` looks for such and has Compose make them anew |
| **Ready** | each container has a health check of its own, which `stack.status` hands on: a service pings itself, a driver and the user's executor say whether they are connected to every service they use. `web-server`'s asks itself for `/`. The sign-in's image has no program for a check, so root's `stack.py` asks its published port for `/ping`. install.sh waits for it (STK-06), since it reaches one service's port alone |
| **Which container is which service's** | for root's program Docker Compose's labels and the container's name; for the sandbox service the label `claude-sandbox.service: <name>`, by which it finds and watches them (NET-06). [Nobody else's container has any of them](#whose-a-container-is) (SEC-119, SEC-121) |
| **Each container** | the user's uid and gid, no capability, `no-new-privileges`, a read-only root file system with a `/tmp`, an init process, `HOME` the user's (SEC-110); `ip_forward=0` and `rp_filter=1` (SEC-107) |
| **Network** | `services`: an outbound network with the services of the stack alone, its subnet inside the range of the runs' networks (INST-144), with a way out, on which the drivers and the user's executor reach the services too. The sandbox service's port alone is published, on `127.0.0.1`, for run.sh (STK-10). `front`, `web` and `signed`: [the web UI's](#the-web-uis-container). The runs' networks are connected later, by the sandbox service. The credential proxy's container, the user's executor's and the web UI's sign-in's have the name `host.docker.internal` for the host (NET-09). `web`, `web-server` and `sign-in`, which pass requests on by a container's name, have Docker's option `ndots:0`: [a name that nobody has](#a-name-that-nobody-has) then leads nowhere |
| **Diagnostics** | the journal: `sudo journalctl -t claude-sandbox-<name>` (STK-11). The web server writes no line for a request, and its errors at `crit` alone, since the others hold the request's whole address (SEC-87) |

| Container | Of [the stack's volume](#the-stacks-volume), at its place in the home | Else |
|---|---|---|
| each service's | below | read-only: the service key |
| sandbox | `sessions/`, `runs/`, `volumes/` and `agent/homes/` of the state; the mirrors; the projects' data and plugins' volumes | read-only `/run/claude-sandbox`, the directory of the broker's socket and not the socket, which is another file after the socket unit's restart |
| agent, credentials, plugin-data, credproxy, delegation | its own directory of the state | |
| poll | nothing | |
| web, orchestrator, sweep | nothing | read-only: the driver's token, the environment file |
| web-server | nothing | nothing |
| sign-in | nothing | read-only: its settings with its secrets, the certificate authorities; in its environment the proxy variables (STK-36) |
| user-executor | nothing | read-only: its token; the environment file, at `/run/stack/environment` and not at its place in the home as in the other three: the settings directory, which is that place, is itself mounted there, and Docker would make a file of root's in the user's own; [what it has of the user's home](#what-the-users-executor-has-mounted) |

The compose file names no path of the user's directly, and none of the volume's. NAME could put a link in place of a directory of theirs, and Docker,
as root, would follow it. So `stack.py` opens each source as the broker opens a mount's (no link on the way, SEC-109), in the volume as in the home, bind-mounts what it opened under
`/run/claude-sandbox-stack/`, and the file names those places, with `create_host_path: false`. `/run/claude-sandbox` alone is named as it is: it is root's, and `stack.py` checks that it is and that nobody else can write on the way to it.
A directory of the volume that is missing `stack.py` makes, as NAME's (0700). After a boot, Docker's own restart of the containers therefore fails until the unit has run;
the unit then starts them.

<a id="the-stacks-volume"></a>
**The stack's volume** (STK-21, STK-22, SEC-128). One Docker volume, `claude-sandbox-<uid>`, made by `stack.py` with the owner's label and never named to Compose, so that no command of Compose's can remove it. In it, NAME's own (0700):

| In the volume | In the containers that have of it, at | Holds |
|---|---|---|
| `state/` | `~/.local/state/claude-sandbox` | [what each service keeps](#what-each-service-keeps), the home copies, the runs' secrets, the volumes' labels |
| `workspaces/` | `~/.agent-workspaces` | the mirrors of `/workspace` |
| `data/` | `~/.local/share/claude-sandbox` | the projects' data (`/data`), the plugins' volumes |

The paths in the containers are those the code always had, so the file backend, the Docker adapter and the services stay as they are; only who opens a mount's source for Docker (`stack.py`, the broker) looks in the volume, at the place
`docker volume inspect` gives. The user cannot open it on the host: nobody but root puts a file into a project's `/data` or takes one out, and none is meant to. A backup of the home no longer has the sandbox's state. As root, `docker volume inspect -f '{{.Mountpoint}}' claude-sandbox-<uid>`
says where it lies. A later backend of the storage port (a database) takes `state/` over without any of this.

<a id="the-stacks-options"></a>
**The stack's options** (STK-28, SEC-122). All that install.sh may say about the stack, five options, handed over together with `stack.up` as JSON. `stack.py` checks each and keeps them in `/var/lib/claude-sandbox/<uid>/options.json`, so that a boot brings up the same:

| Option | From | Becomes |
|---|---|---|
| `without`: names of drivers | `--skip` | that driver's containers (`web`: `web`, `web-server` and `sign-in`) are not in the project, and one that is there is removed |
| `web`: `{address, port, names, demo_ports}` or `{sign_in: {…}}` | `--bind`, `--port`, `--allow-host`; `--sign-in` and what goes with it | the published ports, of `web-server` or of `sign-in`; the command of `web`; the sign-in's settings, networks and that it is there at all |
| `mounts`: `[{path, source, write}]` | what install.sh works out, and `--mount` | [what the user's executor has mounted](#what-the-users-executor-has-mounted). An empty directory that the image has on the way to a mount (`~/.config/claude-sandbox`) is nothing of its own (SEC-122) |
| `environment`: the environment file's text | INST-88 | the secret `environment` |
| `flags`: `[[flag, value]]` | the flags of this `./install.sh` that hold for as long as they are given, `--skip` among them, as they were typed (INST-161) | nothing of the stack. `stack.status` gives them back to the next `./install.sh`, and `web` is started with them, for the update command in the menu's General (WEB-335). Each is a name and one line of text: a file's path, a variable's name, never what the file holds or the secret. No other container has them, a run's and an agent's least of all |

**An address that is not there at a boot** (STK-31): `up` leaves the web server out and notes it; the broker, which runs as long as the sandbox service is connected to it, looks every 20 s and, once the address is there, has that one container started and no other touched. While install-host.sh has the stack's containers out of the way (INST-151) it starts nothing.

The options go over a socket of their own, `/run/claude-sandbox-host/stack.sock`, which no container has: with the operations of the stack on the broker's socket, whoever took over the sandbox service could have had `~/.ssh` mounted into the user's executor's container.

<a id="the-stacks-secrets"></a>
**The stack's secrets** (STK-29, SEC-124). `/var/lib/claude-sandbox/<uid>` is root's, 0700; each file in it is NAME's to read (0400), so that a container of NAME's uid can read what is mounted into it and nobody of the host can get at it but root.

| File | In the container of |
|---|---|
| `service.key`, made by root's program | each service |
| `driver.token`, made from it | web, orchestrator, sweep; run.sh by `stack.token` |
| `executor.token`, made from it | user-executor |
| `environment`, install.sh's | web, orchestrator, sweep, user-executor |
| `sign-in/`: oauth2-proxy's settings file, which `stack.py` writes from the options, the client's three values in it; the TLS certificate and key; the certificate authorities, a copy of the host's bundle | sign-in |

<a id="whose-a-container-is"></a>
**Whose a container is** (SBX-51, SEC-119, SEC-121). Docker Compose knows the stack's containers by their labels alone, and a container has its image's labels too, those of each base image included. No request can name
such a label (the broker takes none but `claude-sandbox.…`), but a recipe or a base image can bring it. What a container labelled `com.docker.compose.project=claude-sandbox` makes Compose do, and made `stack.py` do before it looked for itself (measured with Compose 5.8.1 on Engine 29.10.2):

| Such a container also has | `up --remove-orphans` | `up --force-recreate <service>` |
|---|---|---|
| no `com.docker.compose.config-hash` | Compose leaves it alone; but `stack.py`, which goes by the project's label itself, takes it for the service it names, in `status` and in its look at the ports | the same |
| a hash, and a service the file does not have | stops and removes it as an orphan | nothing |
| a hash, and a service whose own container is as the file has it | removes it as one too many | as below |
| a hash, and a service whose own container is to be made anew: after each update | **removes the service's own container**, puts a new one in the stranger's place, **does not start it, and ends with status 0**: the service is down until the next `up` | the same |

None ran in a service's place, but it takes no intent to keep a service down. A container with a service's *name* makes `up` fail. So neither the label nor the name is enough: a container is a service's own only where all of this holds, which is what Compose gives each it makes.

| | A service's own container has |
|---|---|
| `com.docker.compose.project` | the stack's project, `claude-sandbox` |
| `com.docker.compose.service`, `com.docker.compose.container-number` | a service, and a number from 1 up, without a zero in front |
| its name | `claude-sandbox-<that service>-<that number>`: the number its label gives, not another |
| `com.docker.compose.config-hash` | a value; without one Compose passes the container over, and then fails at its name |
| `com.docker.compose.oneoff` | `False`: `docker compose run` makes the others |

Of two that pass for one service's, the one with the lowest number counts, since each service has one container. It is closed three times, each without trusting the one before:

| Where | What |
|---|---|
| the sandbox service (SBX-51, SBX-53, SBX-54) | the label `com.docker.compose.project` with the stack's project as its value is one of those [the sandbox keeps for itself](#what-a-plugin-may-ask). With another value it is no matter: images built by Docker Compose have it, and a plugin may build on one |
| the broker (SEC-119) | for `sandbox.create` it goes by the labels the container would have: the image's, inherited ones included, and over them the request's. It refuses `claude-sandbox.service`, a `claude-sandbox.kind` of `service` (an agent's image has that label too, `project` or `group`, which is no matter), and Compose's label with the stack's project. It refuses the name `claude-sandbox-<service>-<n>`, whatever the number, and the one Compose gives a new container for as long as the old one is there, `<the first 12 characters of the old one's ID>_claude-sandbox-<service>-<n>`: whoever took that would have the update fail. Of these two the sandbox service refuses the first itself (SBX-46). The broker makes the container of the image it looked at, by its ID, whatever the name leads to by then |
| root's `stack.py` (SEC-121) | before each call that changes something it lists the containers with the project's label, and removes by its ID each that is no service's own by the table above, or not the first of its service. That finds what a broker of before made, and what Compose left half made (`<id>_claude-sandbox-agent-1`). `status` and the look at the ports go by the same reading. So does install-host.sh's "none but the services'" (INST-15, INST-151), but that a second container of a service holds nothing back: it is removed with the first |

**One user of a machine** (STK-18). Before 4.3a a second user could move the ports by hand (`CLAUDE_SANDBOX_SERVICES`) and use the `docker` group. Now root's part is there once: the ports
of the manifests, the broker's socket and units, `/etc/claude-sandbox/compose.yml`, the project `claude-sandbox`, `/run/claude-sandbox-stack`, the services' block of addresses (the last of the range),
the journal's identifiers and the image `claude-sandbox-host`, which holds the user's name, IDs and home. Ports made from the uid would lift one of these alone, so that was not done:
of the ports only the sandbox service's and the web UI's are left with stage 5, and each of the others needs the user's name or uid in it before two can share a machine. The user decided that this is no part of stage 5. The volume and the secrets have the uid in their names, so that a second NAME does not find the first one's.

**Docker's own restart** (INST-15, INST-49, INST-149..INST-151). `configure-build-cache.sh` resets the start count of Docker's unit before it restarts it, since Sysbox's package has just restarted it too and systemd
refuses a unit started too often. Where Docker does not come up all the same, install-host.sh says that Docker is down, not that the build cache is not set, and goes on; the next run starts a Docker that systemd
says has failed, and leaves one that somebody stopped. The services' containers always run, so they alone hold back neither the build cache nor Sysbox: `stack.py make-way` looks that no other container runs, stops root's unit and removes them; install-host.sh does its work; `stack.py back` has root's unit bring them up again, also where
the work failed. Where another container runs, `make-way` ends with status 1 and has touched nothing. Before it removes the first it leaves a note, `/run/claude-sandbox-stack/containers.down`, which `back` removes once they are up. Each run of install-host.sh calls `back`, so one that was cut short is made good by the next (INST-154), and by the unit itself after a boot, which takes the note along. Removed, not stopped: Sysbox's package (0.6.7 and 0.7.1 alike) counts `docker ps -a`, and where it has to set Docker's networks, as on its first install, it ends with status 1 beside any container, running or not. Nothing is lost with them: what a service
keeps is in the stack's volume, which goes with no container, and its diagnostics in the journal. A run's container still holds both back.

<a id="what-the-sandbox-service-can-reach"></a>
**What the sandbox service can reach** (SEC-111). It is the one container that can have others started. No plugin or agent code runs in it, and it takes what comes from a run's containers as hostile (SEC-08). Were it
taken over all the same, it would have:

| | |
|---|---|
| through the broker | containers of the user's from the sandbox's images, with the features a plugin may ask for, a way out to the internet, and mounts from the sandbox's own directories alone (SEC-118); every run's containers, networks and images, which it could end or run commands in |
| through its mounts | the sessions, the runs' records, the mirrors, home copies, projects' data and plugins' volumes, and the secrets of the runs; nothing of the user's home |
| through the service key, which each service has | every identity at every service: as the driver, the agents' login refresh, the credential proxy and what the other services keep; and so, over the jobs of the user's executor, [what that has mounted](#what-the-users-executor-has-mounted): the settings with the authentications, the agents' logins. It could change the settings, and so what later runs do |
| not | root on the host, `privileged`, a namespace, a device beyond the features, Docker's socket or a mount of the host's own (SEC-105, SEC-118); another user's containers and networks (SEC-106); the stack's definition and options, or a command in another container of it (SEC-108, SEC-119, SEC-123); the rest of the user's home (SEC-129) |

So it is worth the user's authentications and logins, and neither the rest of the user's account nor the host. A key for each service would narrow it further; the user decided against it for stage 5.

<a id="what-a-drivers-container-can-reach"></a>
**What the containers of the drivers and of the user's executor can reach** (SEC-124, SEC-126, SEC-129). None has the service key, the broker's socket or anything of the stack's volume.

| | web, orchestrator, sweep | user-executor |
|---|---|---|
| who can connect to it | web: the web server alone (SEC-127). The other two listen nowhere | nobody: it listens nowhere |
| holds | the driver's token, the environment file | its own token, the environment file, what is mounted of the home |
| so whoever took it over could | do all that a driver may at every service: start and end runs, read their conversations, change settings, and so have a run use every authentication. Read no secret's value (SEC-126) | read and change the settings, the authentications and the logins; answer the services' jobs falsely. Start no run, and read no run's plan or conversation but those plans it works out |
| whose code runs in it | the sandbox's own | plugin and agent code without a run too (the polling sources): a boundary towards the host and the service key, none towards the settings and logins (SVC-33) |

**The web server's and the sign-in's containers** hold less still. The web server has the pages, which are the same for everybody, and no secret: whoever took it over could change what the browser is shown, and so act as whoever has the web UI open. The sign-in has its own secrets: whoever took it over could let
anybody through to the web UI. Neither reaches a service, a run or the stack's volume.

<a id="the-host-image"></a>
### The host image

Debian trixie, pinned by digest, built by install.sh through the runtime port (STK-05, lab/021). `image.build` takes a context directory with its own
Dockerfile, so install.sh lays one out: the recipe, the checkout less its `.git` and the tests, and the host's certificates.

| In it | Where, and why |
|---|---|
| the checkout's code | `/opt/claude-sandbox`, whatever the checkout's own place is. It holds all that the agent's image is built from, since the sandbox service builds that one from here (`Dockerfile`, `src/`, `agents/`, `plugins/`), and beside that only `drivers/`, which that image takes nothing of, so that the digest of what it is built from (INST-134) is the checkout's; the commit it was built from is beside it, `/opt/claude-sandbox.commit`: a daemon reads the version it logs (LOG-20) from `<code>.commit`, `<code>` being the directory its code lies in. A daemon that a test runs from a checkout has no such file beside it and asks git |
| the Python environment | `/opt/venv`, Python 3.13 with the packages of `uv.lock`, never the checkout's `.venv` (lab/022) |
| **no web pages** | nor `web/`, Node or oauth2-proxy (STK-05): the pages are in [the web server's image](#the-web-servers-image). |
| programs | `jq`, `git`, `curl`, `ca-certificates`, and every manifest's `hostPackages`; `PATH` includes `/usr/sbin`, where Debian has openconnect |
| **no agent's program** | Claude Code and the like are not the sandbox's to pass on, and this image is pushed to a registry that may be public (STK-33). CI looks into the image before it pushes it (CI-43). [An agent's sign-in](#an-agents-sign-in) runs in a container of that agent's own image instead |
| a user | NAME's name, uid, gid and home in `/etc/passwd`: ssh starts for no uid without an entry (lab/021) |
| the home directory | NAME's own, 0700 and empty, with `.local/state/claude-sandbox` and the other directories on the way to a mount; those on the way to an option's mount Docker makes, as root, which is no matter to the user's executor. Were they missing, the runtime would make them as root, and the services refuse a state directory that is not the user's (SVC-11, SEC-94) |
| the host's certificates (STK-16) | added to Debian's bundle: the first there is of `/etc/ssl/certs/ca-certificates.crt`, `/etc/pki/tls/certs/ca-bundle.crt`, `/etc/ssl/ca-bundle.pem`, `/etc/ssl/cert.pem`. `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` name the bundle in every container from the image. A run's own such variables do not count (USR-16, USR-18) |

The commands of a run's containers name programs of the image, never of the checkout a driver runs from: `runs.command()` is
`/opt/venv/bin/python /opt/claude-sandbox/src/interfaces/driver/host/__main__.py`, and the executor's command likewise, which the run's process names from there. A driver of another
version than the image is one whose checkout was edited since the last `./install.sh`; each op's args say where the two do not fit (SVC-49).

<a id="the-web-servers-image"></a>
### The web server's image

`claude-sandbox-web-server` (STK-34), built by install.sh as the host image is, and by CI by the same rules, each of the two when its own inputs change (CI-46). Two stages, both from official images pinned by digest: Node, which builds the pages from `web/` and the plugins' and agents' `web/` parts (WEB-10) and stays behind;
and nginx, with the pages and one configuration file. No user's name, no certificate and no option is in it, so CI's is the one install.sh builds.
The page build fetches its packages from where the host does, which may be behind a proxy that opens TLS: so install.sh lays the host's certificates (STK-16) into the build's context, and the recipe mounts them into the page build's stage alone, for the one step. No layer has them, nor the finished image, and they are left out of the digest of its inputs, so that a renewed certificate builds nothing anew. nginx is under a BSD licence and its image may be passed on.

<a id="jobs-and-their-executors"></a>
### Jobs and their executors

A **job executor** is one program of the driver interface (layer 5), on layer 4's service client. It connects to the services
as a client and takes their jobs, as the orchestrator driver takes the delegation service's requests: no service
calls it, nothing has to find it, and it listens nowhere. A run's executor is a container of its own (SBX-32); the user's is a container of the stack, `user-executor`, the one
that opens the user's own files.

The program is `src/interfaces/driver/host/executor.py`, without arguments. With a token of `executor@<run>` in
`SANDBOX_SERVICE_TOKEN` it is that run's executor, started by the sandbox service; with none it is the user's, which reads
`executor.token`, a secret of its container. It is of no service's or driver's manifest (JOB-03).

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

An executor takes from a service the kinds that the table below gives that service for that executor, and answers any other `bad_request` (JOB-09): of the user's executor the sandbox service has `user-files`, `plan` and `settings` alone.

`args` is a list of texts and `input` a text, the job's standard input; `tokens` is `{identity: token}`; `env` is there for a
run's job alone; `timeout` is in seconds, left out for what lasts. An executor starts `views.py job KIND ARGS…`. The `job`
requests go in their order over a second connection.

| Kind of job and its arguments | For | Executor | As | Lives |
|---|---|---|---|---|
| `plan`, without arguments; its input JSON, `{args, env, directory?, effort?, record, files}` ([a run's plan](#a-runs-plan)) | sandbox | the user's | nobody: no token, no environment of a run's | 60 s |
| `settings`, without arguments: a worker of core code that [reads and saves the settings](#the-settings-worker) (USR-19) | sandbox | the user's | nobody: no token, no environment | as long as the service |
| `stage RUN`: the run's job, its hooks (SBX-01) | sandbox | the run's | the job itself as `agent:<name>@<run>`; handed a token for the agent and each plugin | the run; kept when the service goes (JOB-08) |
| `page-command PLUGIN NAME [ARG]` (SBX-22), in an empty directory of its own under `/tmp`, which goes with it (MIR-07) | sandbox | the run's | `plugin:<name>@<run>` | 20 s |
| `page-server PLUGIN` (SBX-23) | sandbox | the run's | `plugin:<name>@<run>` | the run, kept when the service goes |
| `mint plugin\|agent OWNER CREDENTIAL` (CRED-06) | credentials | the run's | `plugin:<name>@<run>`, `agent:<name>@<run>` | its timeout |
| `provide PLUGIN TYPE WHICH`, `gives PLUGIN TYPE` (CRED-11) | credentials | the run's | `plugin:<name>@<run>` | 30 s |
| `view-provide PROJECT PLUGIN TYPE WHICH`, and the `catalog` it needs | credentials | the user's | `plugin:<name>` | 30 s |
| `credential-provider PATH OPTIONS` (CPX-03), `OPTIONS` as JSON; its input the [authentication its options name](#a-providers-authentication), if any | credproxy | the run's | whoever served the route | 30 s |
| `paths`, `catalog PROJECT` (POLL-46, POLL-10) | poll | the user's | nobody: no token | 30 s |
| `action PROJECT PLUGIN NAME ARG` (POLL-10) | poll | the user's | `plugin:<name>` | 30 s |
| `status PROJECT PLUGIN`, the change as JSON its input (POLL-44) | poll | the user's | `plugin:<name>` | 60 s |
| `suggest PLUGIN GROUP`, the setting's value its input (POLL-45) | poll | the user's | `plugin:<name>` | 60 s |
| `worker PROJECT PLUGIN SOURCE`: a source's job worker (POLL-10) | poll | the user's | `plugin:<name>` | while a want names the source |
| `agents`, without arguments: the names of the agents there are, before each agent's `agent-forget` (AGS-12) | agent | the user's | nobody: no token | 60 s |
| `agent-signed-in AGENT`: whether there is a login file, and [in a container](#an-agents-sign-in) whether the agent's program takes it (AGS-16, AGS-17) | agent | the user's | `agent:<name>` | 60 s |
| `agent-suggest AGENT`, `agent-models AGENT GROUP`, `agent-forget AGENT RUN_ID` (AGS-11, AGS-12) | agent | the user's | `agent:<name>` | 60 s |
| `user-files`, without arguments: a worker of core code that [watches files and gives entries](#the-user-files-worker) (USR-05, USR-09, UPX-29) | poll, credentials, credproxy, sandbox (USR-13) | the user's | nobody: no token, no environment | as long as the service |
| `user-tree PATH NAME…`: the path, then the names to leave out: a directory (or a file, or a link) as `cp -a` sees it, less the names (those in the path itself, not deeper), as a tar on its output, up to 4 GiB, passed on as it comes (AGS-03); a link is given as a link, `PATH/.` is the directory it leads to; exit status 4, the path on its standard error, where nothing is there | agent | the user's | nobody: no token, no environment | 600 s |
| `user-login PATH`: takes the exclusive lock (`flock`) on the file's directory, waiting for it, then prints the file; it replaces the file as it is told and [keeps the lock as long as it lives](#the-lock-of-a-refreshed-login) (AGS-08, AGS-13) | agent | the user's | nobody: no token, no environment | 60 s |
| `agent-sign-in AGENT`: has [the sign-in's container](#an-agents-sign-in) started, prints what an image's build says and then the link, takes the code as a `say`, writes the login, then runs the after-sign-in hooks (AGS-11, AGS-16) | agent | the user's | `agent:<name>` | until its code came, or another sign-in |

A worker prints `{"ready": true}` once its plugin is loaded, then one line for each line it is sent (`say`). What only the
service knows of a page server's job (the port it is to listen on and its secret, SEC-114) it hands as JSON in the job's `input`; the
server says where it listens with a line `{"host", "port"}`, since VS Code's listens in a container of its own.

<a id="the-user-files-worker"></a>
**The worker `user-files`.** One for each service that has asked for one, started at its first need and again as an executor
connects. Each line either way is one JSON object:

| The service says | The worker prints |
|---|---|
| | `{"ready": true}`, first |
| `{"watch": [path, …], "seen"?: {path: version}}`: watches these files too, on top of those it watches already | `{"changed": path, "version": version}` each time one changes, is made, is replaced or goes. With `seen`, also at once for each path of `watch` whose version is not the one given, or that `seen` lacks; without it, for later changes alone |
| `{"look": path}` | `{"look": path, "version": version}`: the file as it is now, at once |
| `{"get": name, "settings_dir"?: path, "host_files"?: {VAR: path}, "plan"?: true}` | `{"get": name, "entry": {…}, "files": {field: base64}, "host_files": {VAR: base64}, "more"?: {path: base64}}`: the entry as `auth.json` has it now; what each of its files that is in place holds, by the field's name without `File` (AUTH-03); the file of USR-11, where the entry needs it and it is there; `more`, the [further files a Google credential names](#federated-google-credentials), by the paths it names them by. With `plan`: `{"get": name, "plan_files": {<path in the plan>: base64}}`, that credential and its further files as a run's plan would hold them now. Else `{"get": name, "error": why}`: no such entry, a file that others may read (AUTH-05), no JSON |

- **A file's version** is a JSON value that is another once the file is another: its device, inode, size, mode and times (mtime, ctime), and always a digest of what it
  holds, so that a file has one version at any time, whenever it is looked at. A further write may leave the times as they are, which is what the digest is for; the worker
  reads a file again only where its times changed or are less than 2 s old. A file written again with the same content has other times, so another version, and counts as changed (USR-05): what was
  derived from it is made once more than needed (a project's reused token, say, once its settings are saved unchanged), which is cheaper than two rules of what a change is. `null` where there is no file, which is how a service learns that one is gone. One function of the
  driver interface (`versions.py`) makes it, for `catalog` as for the jobs here, and only the executor's jobs make and compare one; a service hands it on as it got it.
- **A version is one reading.** Its times and its digest are of one open file. Where, once that was read, its times are others or the path leads to another file, it is read again, five times at most, so that nobody is told a version that the file never had. Of a file that
  changes each time the last reading counts; its times are not the file's any more, so the next look tells of it.
- **No change goes untold between a read and its watch** (USR-09). Whatever job reads a file for a service answers its version as it was
  *before* it was read: `catalog` in its `files`, also where it fails (`{"error": why, "files": {…}}`), a provider in its `files` (from
  `login_lock`), `user-login` with the file. The service hands these on as `seen` when it has the file watched, and drops what it derived once
  told `changed`. That it does so at once for a file that changed meanwhile closes the gap; a second read after the watch is not needed.
  A file the worker watches already the service does not have watched anew: whatever changed since the worker's last look at it is told as ever.
- **A job under way when a change is told** may have read the earlier content: its answer is not reused, and it is run again (USR-05).
- **The executor away.** The service cannot know of a change then. It goes on with what it has, and watches again with `seen` as soon as
  one connects, which tells it of what changed meanwhile.
- **Where `get` looks**: in the executor's own settings directory, and for the file of USR-11 at its variable in the executor's own environment, else its
  default (gcloud's directory as the executor's `CLOUDSDK_CONFIG` has it), unless the service hands it `settings_dir` or `host_files`. Only the credential proxy does, and only what the driver gave it with the run
  ([a run's plan](#a-runs-plan)), so that a run of another settings directory keeps to its own authentications.
- A `get` is answered in its turn; nothing of what it gives is written to a log.

<a id="the-settings-worker"></a>
**The worker `settings`** (USR-19, SEC-126). What a driver shows and saves of the settings directory, each line either way one JSON object. The sandbox service passes on what its op `settings` was asked, the driver's alone; checks of a value against its declaration, the layering of
the files and the masking are the driver interface's, in the job (`config.py`, `scopes.py`, `auth.py`, and what `drivers/web/domain/authentications.py` had).

| The service says | The worker prints |
|---|---|
| `{"id", "read": what}`: `system`, `group:<name>`, `project:<name>`, `roles` | `{"id", "ok": the file's content}`; `not_found` where there is none |
| the same of `projects`, `groups` | of `projects` `{<project>: <the group its file names, "" for none>}`, of `groups` `{<group>: <the agent its runs take>}`, in their order |
| the same of `auth` | `{"exists", "config", "files"}`: whether there is an authentication file; its entries, with `(saved, not shown)` for each field but those that the entry's own type declares as no secret (AUTH-13); `files`: `{<entry>: {<field>: {kind, size, modified}}}` for each file in place (AUTH-21) |
| `{"id", "save": what, "value"}`: a file as `read` names it, or `role:<name>`, that role alone put in the roles' file | `{"id", "ok": true}` once the file is replaced in one step, or `{"id", "error": {kind, message}}`; `too_large` where the file would hold more than 640 KiB of its own |
| `{"id", "remove": what}`: `group:<name>`, `project:<name>`, `role:<name>`, or `file:<entry>/<field>`, an authentication's file | the same; `not_found` where there is none |
| `{"id", "file": [entry, field], "data": base64}` | the same, for an authentication's file (AUTH-20) |

- **What a job is given.** A run's job gets the run's environment with the `start`, and finds the files of [the run's plan](#a-runs-plan) (USR-03) in its
  container, `SANDBOX_SETTINGS_DIR` pointing at a settings directory there that holds the plan's entries of `auth.json` alone (AUTH-24); a job without a run the executor's own,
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
- **The run's job and time.** Only the executor counts the 60 s of the exit hooks (SBX-05), which run in the job's own process alone (PLG-20). A job that ended leaves
  its processes 5 s after a SIGTERM (JOB-11). One that a hook forked has the job's own handler, and ends at once on a SIGTERM, SIGHUP or SIGINT, with 128 plus the signal; one forked while the exit hooks run holds signals back as the job does then, and is killed after the 5 s. The gcp-vm broker, no process of the job's, has 30 s to send its VM's deletion (SBX-38).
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
- **What a run's executor cannot do.** Its container holds the tokens of its run's plugins and agent and the files of its plan:
  not the driver's token, not the service key, no other file of the user's (SVC-33, SEC-116).

<a id="what-the-users-executor-has-mounted"></a>
**What the user's executor has mounted** (USR-20..USR-22, USR-26, SEC-109, SEC-122). install.sh works the list out with the driver interface's own functions, as the user, each time it runs, prints it and hands it to root's program as the option `mounts`:

| What | Which | |
|---|---|---|
| the settings directory | `SANDBOX_SETTINGS_DIR`, else `~/.config/claude-sandbox`: `settings.json`, `roles.json`, `groups/`, `projects/`, `auth.json`, `auth-files/` | written; made where missing |
| the agents' `userFiles` with `writes` | claude's config directory: `homeDir`, else `~/.claude` | written (the login alone, AGS-15); made where missing, for a sign-in |
| the agents' other `userFiles` | copilot's config directory: `homeDir`, else `~/.copilot`; `~/.claude.json`, a file alone | read |
| `hostFiles` of the core and the plugins | the directory of Google's application default credentials (`CLOUDSDK_CONFIG`, else `~/.config/gcloud`; `GOOGLE_APPLICATION_CREDENTIALS`, by `--env`); ca-certs' `dir`, else `/usr/local/share/ca-certificates` | read |
| what a federated Google credential names | the directory of each further file (USR-12) of the credentials in `auth-files/` and of the application default credentials | read |
| `--mount DIR` | whatever no setting names: a project's file of `PROJECT_CONFIG_FILE`, what a link in one of the above leads to | read |

- **A setting that names a path** counts as every project, group, role and this machine's settings have it: `homeDir` and `dir` today. So a user who changes one runs `./install.sh`, and nothing more; until then a run that needs the path is refused, and says so (USR-21). A setting of its own for this
  would be a second place to say the same.
- **Always the directory, never the file.** Programs replace a file by a rename, and a container that has a single file mounted keeps the one that was there. A lock on the directory (AGS-13) and a renewed file in it hold on both sides, since it is the same directory.
- **The one exception: a file that lies directly in the home** (USR-22), `~/.claude.json` with the user's MCP servers. Its directory is the home, which is never mounted. So it is mounted alone, as it was when the container was last started from new, and a server added on the host after that is known
  with the next `./install.sh` or restart of the stack. The user chose this over the whole home and over a copy at each run, as [stage 6](#what-stage-5-leaves-to-stage-6) drops the user's Claude settings altogether.
- **What is refused is known by where it really is** (SEC-122): the home, the directories above it and the sandbox's state (`~/.local/state/claude-sandbox`, the place at which the containers have theirs with the keys) as they are spelled and with every link resolved, so that a home that is a link is no way round it; and the directories of the broker's sockets, `/run/claude-sandbox` and `/run/claude-sandbox-host`. A home that is a bind mount of another path is not recognised by that other path.
- **A mount that is gone at a start** (USR-26): one to read alone is left out, with a warning in the journal, and is back with the next start at which it is there; the options stay as they are. A link in its place, another owner or a missing directory that is to be written to stops the stack.
- **Each at its path as it is written**, its source with every link on the way resolved by install.sh. So `~/.claude` may be a link into a dotfiles repository; a link *in* a directory that leads out of all of these leads nowhere in the container.
- **A path that is not there** is not mounted either. The container cannot tell it from one that is there and not mounted, so there is one message for both.
- **A sign-in** needs the login file's directory alone: the job writes what [the sign-in's container](#an-agents-sign-in) left into the file, under its lock (USR-23). The agent's program never runs beside the user's own directories.

<a id="an-agents-sign-in"></a>
### An agent's sign-in

The agent's program is in the agent's own image alone (STK-33). So its sign-in and its sign-in check run in a container made from that image (AGS-16, SBX-57). Only the sandbox service can start one, and no service calls another, so it is the job of the user's executor that asks for it, as `agent:<name>`:

```mermaid
sequenceDiagram
    participant W as web UI
    participant A as agent service
    participant X as job in the user's executor
    participant S as sandbox service
    participant C as sign-in's container
    W->>A: sign_in
    A->>X: agent-sign-in claude
    X->>S: agent_command (claude auth login)
    opt no image of the agent yet (SBX-58)
        S-->>W: what the build prints, over the job and the agent service
    end
    S->>C: started from the agent's image, with a way out
    C-->>W: the link, the same way back
    W->>C: the code, the same way there
    C-->>S: exit status 0, the login file
    S-->>X: both, and the container and its network removed
    X->>X: written into the user's login file under its lock, then the after-sign-in hooks
    X-->>W: signed in
```

| | |
|---|---|
| **The op** | `agent_command`, of the sandbox service, for an agent's code without a run alone (`agent:<name>`, SVC-27): `command`, a list; `env`, the proxy variables of the environment file; `login`, `{path, data?}`: where in the container's home the login file belongs, and for the check what it holds; `build`: whether an image may be built. A stream both ways: `{"build"}`, `{"out"}`, last `{"exit", "login"?}`; to it `{"in"}` |
| **What names the command** | the job, which reads the agent's manifest. The service reads no agent's manifest and starts nothing of an agent's itself (SVC-83): it runs a command it is handed in a container, as for `run.start_process` |
| **The login's place** | the entry of the manifest's `userFiles` that has `writes`: on the host in the directory that this machine's settings give (`homeDir`), in the container at the entry's `default` below that container's home (`~/.claude/.credentials.json`). So nothing of the core says where Claude Code keeps its login |
| **The image** | the newest built for a session of the agent (`image.list`, by the label of its agent). With none, a sign-in's own: `claude-agent:<agent>-sign-in-<hash>`, the same Dockerfile with `AGENT` and an `ENABLED_PLUGINS` that names no plugin. A later session's build finds its layers up to the plugins' in the build cache. It is an old image once the agent has one of a session (INST-136) |
| **The container** | `claude-sandbox-sign-in-<id>`, a name of the sandbox's own (SBX-46); the image's user `node` and not its entrypoint, `unprivileged`, with a `reaper`; an outbound network of its own, made for it and removed with it; `host_services`, for a proxy on the host. No mount, no token, no key (SEC-132) |
| **How the login gets in and out** | by `workload.exec`, on a command's input and output, while the container's own program holds it open: never as a mount, and never in what that program prints, which Docker keeps as the container's log. The user's certificate authorities (STK-16) go in the same way, and the variables that name them |
| **How long** | as long as the job: until the code came and the sign-in ended, or another sign-in of the agent took its place. The check has 60 s |
| **The page** | `sign_in` answers a stream: `{"building": <text>}` while an image is built, last `{"link"}`. Its 60 s for the link begin once the image is there. The tab that a click opens would stay empty for minutes, so the page closes it at the first `building`, and shows the link in the dialog (WEB-339) |

The sandbox service has the login in its memory as it passes it on. That gives whoever took that service over nothing new: with the service key it could have it from the agent service's jobs already ([what it can reach](#what-the-sandbox-service-can-reach)).

**Limit.** An image built for a sign-in has none of the ca-certs plugin's certificates. Behind a proxy that opens TLS, its build cannot fetch the agent's program; the user then signs in with their own Claude Code on the host, or starts a first session with a `claude-token`.

<a id="the-session-daemon"></a>
### The sandbox service

```
 driver (the web UI's server, run.sh)                the driver interface's sessions.py, terminal.py
      │  start (arguments and environment, USR-02) · settings · list · attach · prompt · tell · stop · remove · watch    (the driver alone)
      ▼                                              ── plan · settings ──► the user's executor
 sandbox service   daemon.py, sessions.py            in its container of the stack
      │  every session: who it is (its run, its starter's project, role and branch),
      │  and a chat's conversation: its events folded, the prompts typed before its agent
      │  was ready, the question that is open, its side chats
      │  the run's networks (network.create, .connect) · every container of the run (workload.run, .watch)
      ▼
 the run's container ── holder.py    keeps what the process prints, takes what it is sent; on pipes (a chat) or on a
      │                              terminal of its own (a run started in a terminal); connected as holder@<session>
      ▼
 the run's process ── open_run on every service it needs, then hold_run: a connection as long as the process (SVC-76),
      │               on which the sandbox service hands it its job's output (SBX-20)
      │        the run's executor's container ── the run's job (the run's agent.py and plugin.py hooks, each with its
      │               own token; their run.pass_* · put_credential · data … go to the services)
      ▼  once after_host_stages are done, it asks for the run's container (SBX-03)
 sandbox service ── builds the image, starts the agent's container with the run's spec, detached, its input open
      │             (workload.run), and carries its terminal or pipes to the run's process and back, from the byte that
      ▼             process has reached in each output (workload.attach, SBX-10)
 the agent's container; once it is gone or the run's process ends, the session's tied containers are removed (SBX-14),
 then the run's job runs the on_exit hooks and ends (SBX-04), then the run's containers, secrets and networks go (SBX-33, NET-07:
 the networks once the plugins' processes are gone too, which have 30 s, SBX-38)
```

There are two kinds of session: a *chat* (on pipes, conversation understood) and a *terminal* (raw bytes, kept by the holder).
A session's summary, which `list` and `watch` give a driver, has beside who it is and how it stands its run's `mirror`: the name of the volume of the run's mirror while the run is open and has one, else `null`. A driver sees none of the mirrors itself, and learns from this alone whether the run's page commands can be asked for (MIR-09).

<a id="a-runs-plan"></a>
**A run's plan** (USR-02, USR-03). A driver hands `start` the run's arguments, as run.sh takes them (`args`), and the environment the run is started with (`env`), and nothing it has read. A run without a project is known by the directory it is started in (INST-01), which run.sh alone hands over (`directory`). The sandbox service has the user's executor work the plan out with the driver interface's code (the job `plan`),
whose input has these three, the reasoning effort the starter asks for (`effort`, no argument of run.sh's), the run's `record` and the project files that the runs' records name (`files`, INST-138: the one field of a record that the service reads, SBX-17), since a job without a token can ask no service for them, and starts the session with what comes back: the plan, the command of the run's process, what the session is known by (its key, its demo's locks, its meta), and the model and effort its agent is told. Where there can be none, `start` answers `refused` with the message, and there is no session.
From then on nothing of the user's is read for the start: files that change or go afterwards make no other run.

| Field of `plan` | Holds |
|---|---|
| `run` | what the run's process needs of the configuration: `id` (the run's on the services), `env` (its environment, with `SANDBOX_HOST_NAME`, USR-10), `agent`, `plugins`, `resume`, `chat`, `record` (a new run's, SET-82), `starter` (the starter's environment, ORC-61), `known` (the projects and project groups there are, INST-136), `said` (what the run's user is told of how it was worked out) and `began` (for LOG-26). The driver interface's own, which the service does not interpret |
| `files` | `[{path, data}]`: each file of the plan by its path in the plan's directory, its content in base64: `settings/auth.json` with the entries the run names alone, `settings/auth-files/<entry>/<field>`, `host/<VAR>` for a declared file, `host/<VAR>/…` for what a declared directory holds, `further/…` for the [further files of a Google credential](#federated-google-credentials). Such a credential names them by their place in the plan's directory, `/tmp/plan` in every executor's container |
| `paths` | `{VAR: path}`: each variable that is to name a path in the plan's directory: `SANDBOX_SETTINGS_DIR`: `settings`, the variables an entry's files fill, those of `hostFiles` |
| `user` | the user's own paths as the job `plan` had them, resolved: `settings_dir`, and `host_files` (`{VAR: path}`, of USR-11's file). Texts to name a place by: nothing of the run opens them, and the run's job is not handed them. Also `entries` (the names of the authentications the run's configuration names, CPX-09) and `agent_files` (what the agent's `userFiles` come to, `[{path, kind, writes}]`, each path as written, not resolved: USR-17) |
| `follow` | `[{entry, path, version}]`: each further file of a Google credential (USR-12) by its path on the host, with its version as it was read, for the sandbox service to have watched (USR-13) |

- **What counts as named**: every setting of type `auth` with a value in the run's configuration, wherever it is declared: one of its own, a field of
  an object, an entry of a list (a route's, a VPN service's, a `tokens` entry's), the agent's profile's, one given by `--set`.
- **`hostFiles`**: `{env, default, kind}`. The path is the variable's value (a setting's of the same manifest, which may be the one that names it,
  else the environment's the run is started with), else `default`. A `~` that begins it is the user's home. One that is not there or cannot be read is left out, its
  variable the path as configured (USR-07).
- **Google's application default credentials** (USR-11) are declared once, in the core's `kernel.json`: a `hostFiles` entry of the variable `GOOGLE_APPLICATION_CREDENTIALS`, the kind `file`
  and the `authType` `gcp-service-account`, whose default is `application_default_credentials.json` in gcloud's directory: the one `CLOUDSDK_CONFIG` names, else `~/.config/gcloud`. No manifest declares them: token-auth's
  mint, gcp-vm's broker and upstream-proxy's routes all need them, each through an entry of that type, so the entry decides. A run gets them where it names
  such an entry without a `credentialFile` in place, and its code finds them by the variable, as Google's library does; the credential proxy gets them with
  the entry (`get`), and where there are none asks the host's metadata server alone, never Google's library to look for a file (USR-01); a job without a run (a view's token) finds the user's own, being the user's executor's. The variable stays
  unset where the user set none and the file is not there, so that a host whose identity is its metadata server works as before, from a container with a way out too.
- <a id="federated-google-credentials"></a>**Federated Google credentials** (USR-12..USR-14; part 4.3a). Such a credential holds no secret but says where one is, in files that are renewed while a run goes on (an hour's token, a certificate). One function of the
  driver interface finds them (`credential_source.file`; the certificate configuration, by default `certificate_config.json` in gcloud's directory, with its `cert_path` and `key_path`; `trust_chain_path`)
  and writes the credential with other paths in their place. One that impersonates a service account says so in its `service_account_impersonation_url` and names its files in the same places. One of the type
  `impersonated_service_account` with a federated credential as its `source_credentials` is no case of these: Google's library refuses it, on the host as in a run, so no file is looked for in there. Everyone who needs a Google token has them by it:

  | Who | Has them |
  |---|---|
  | a run's jobs (token-auth's mint, gcp-vm's broker) | in the plan, beside the credential, whose paths name them there. The sandbox service has the files of `follow` watched (`user-files`, with `seen`), and once told `changed` asks `get` with `plan` and puts each value anew (`secret.put`). Nothing else in a plan is ever put anew: where `get` answers another credential than the run has, the service puts nothing and logs it. It cannot read what it put, so it keeps with the run a digest of each file of the plan that is not under `further/` |
  | the credential proxy | in `more`, with each `get`. It writes them and the credential to a directory of its own under `/tmp` for the length of one mint, since Google's library takes paths alone |
  | a job without a run | where they lie: it is the user's executor's |

  A credential whose token a program gives (`executable`) stops the run's start: no container has the program, and running it on the host for a run would be a new door.
- <a id="what-a-runs-containers-are-handed"></a>**Where the files lie, and how the run's process gets the rest.** The service takes the plan apart as the session starts, and keeps none of it itself:

  | Container, named by the session (SBX-32) | Mounted read-only at `/run/claude-sandbox` | Holds |
  |---|---|---|
  | the run's, `claude-sandbox-run-<session>` | the secret `sandbox/<session>-run` | `driver` and `holder`, the two tokens; `plan`: the plan's `run`, `paths` and `user` as JSON |
  | its executor's, `claude-sandbox-executor-<session>` | the secret `sandbox/<session>-executor` | `token`; `plan`: `{paths, files: [{path, key}]}`; and each file of the plan as a value of its own, `key` (SEC-117) |

  A secret is flat, a plan is not. So the executor, as it starts, makes the plan's directory at `/tmp/plan` (0700), each file in it a link to its value, so that a value put anew
  (USR-13) is what the next reader finds. The variables of `paths` name places there, in the environment of the run's jobs, which the run's process sets before it opens the run anywhere. A
  file is one value, at most 640 KiB, as all of them together are (USR-06). `open_run` takes no `plan`: it names the session. The containers and secrets of a resumed run are another session's.
  What the run's own containers write themselves (a holder's or an executor's diagnostics) goes to the journal, `sudo journalctl -t claude-sandbox-run` (STK-11): the broker gives a container of the kinds `run`, `executor` and `plugin` Docker's `journald` driver, from which `workload.log` still reads the
  last 20 lines SBX-35 wants. What a run's process prints is none of it: that goes over the holder's connection.
  The environment that `start` is given is only what the plan is worked out from: the run's own is the plan's, less what the image sets (USR-16).
- **Which settings directory.** The executor's own, for every run. A start whose environment names another in `SANDBOX_SETTINGS_DIR` is refused (USR-24); one that does not set the variable names no other.
- **What a resume goes by**, whichever driver asks for it, `run.sh --chat --resume` among them: the model and effort last picked, as the record has them (SET-75).
- **The demo's lock** is that of the project and the branch the plan has, whatever the start named: for a project group's run on a project, and for a resume that names no project, run.sh's too; of a resumed group's run they are its record's (DEV-80, DEV-83, ORC-235).
- <a id="a-run-without-a-session"></a>**A run without a session.** `runs.command()` is also a process of its own, itself the driver: it works the plan out, does the run and exits with the run's exit status, 1 where the plan is refused (USR-06).
  No driver of the sandbox starts one so; its tests do. Such a run has no session, so its process hands its plan with the driver's op `hand_plan`, which puts the files in the secret of an executor's container and answers an id for `open_run` to name as `session`; it is let go
  of where no run is opened with it within 60 s. For the tests' sake too, `open_run` without a `session` gives the run such an id itself, and `start` takes a session that is no run by its `argv`, in place of `args`.
- **Which settings directory a run's process names to the polling service** (POLL-22): the plan's `user.settings_dir`, in its `hello`. The run needs that service to make
  its branch (ORC-236). The name gives nobody anything: the service compares it with its own and opens nothing by it, so whoever names another is refused, and
  whoever names the service's own is served what every client is.
- **`run.sh --chat`** (INST-111) starts such a session as every driver does, prints its id as soon as the service has answered the `start`, on a line of its own, and stays until the session has ended. Then it prints
  the session's `boot` events, what the run printed that was no event of its chat, since with the id alone a run that failed would not say why.

**Why the run's process asks, and does not start the container itself.** Whoever starts a container needs the runtime's door, the
broker's socket. So the sandbox service alone does it (SEC-111). A restart of the service still ends no session: the agent's
container runs on, its input stays open, the runtime keeps what it prints, and the run's process asks again and goes on
from the byte it had reached in each output (SBX-10, RTM-16). A build that was cut short is asked for again, and Docker's build cache makes that cheap (SBX-31).
Images are built one at a time by the one daemon, so there is no lock file. Which projects and project groups there still are, which
decides what images are old (INST-136), the driver says with each start.

<a id="a-services-container-made-anew"></a>
**A service's container made anew** (SVC-38, NET-06). No container of a run is the stack's, so none ends with a service's. A container the runtime starts again after a crash keeps its networks; one that is made anew
is on `services` alone, until the sandbox service has connected it:

```mermaid
sequenceDiagram
    participant D as Docker (stack)
    participant S as sandbox service
    participant X as another service
    participant R as a run's containers
    D->>S: started first (depends_on)
    S->>S: connects itself to the networks of each run open or ending
    Note over S: only now its 30 s begin (SBX-28, SVC-37, JOB-12)
    D->>X: started
    S->>X: sees it start (workload.watch, 2 s), connects it (at most 10 s)
    loop every 0.5 s
        R-->>S: holder, hold_run, jobs of the executor
        R-->>X: hold_run, jobs of the executor
    end
    Note over X: a run nobody has held for 90 s is closed (SVC-37)
```

| Who | Reconnects to | What waits meanwhile |
|---|---|---|
| a session's holder | the sandbox service | up to 64 MiB of output; then the process waits (SBX-27) |
| the run's process | each service it holds the run open on; the sandbox service for the agent's container (SBX-10) | its place in each output, and the input not taken yet |
| the run's executor | sandbox, credentials, credproxy | the run's job and page servers run on (JOB-08); a mint or provider job is lost with its call and asked for again |
| the drivers and the user's executor | every service, on `services`; run.sh the sandbox service, at `127.0.0.1` | as before |

- **The numbers fit together.** Docker starts a crashed container again after 0.1 s, twice as long each time it fails within 10 s, and at most after 60 s (STK-04). A service's own absence closes nothing: its time begins with its start. What could close a run is
  another service waiting for a sandbox service that is away: 60 s until that starts, 10 s to connect, so the others wait 90 s. The sandbox service's own 30 s begin once it is on the runs' networks.
- **A client in a run's containers** waits 30 s for a service in place of 10 s (SVC-08), and the run's process 90 s for the sandbox service while it starts its run: a hook's call then outlasts an update. One already under way when the service goes fails as ever (SVC-80).
- **A holder or an executor that has never connected** is no lost one: starting a container takes longer than 10 s on a slow disk. SBX-35 gives it 30 s from its start.

**Is a run alive?** Two signals, side by side. The connection its processes hold is the first: it is there without asking the
runtime, and it ends within 0.03 s of their container (lab/033). `workload.watch` is the second, for what a connection cannot say: that a
container never came up (SBX-35), with which status it ended (SBX-34), and, as the service starts, which runs' containers still run,
without waiting 30 s for each to connect: after a reboot none does, and the chats are resumed at once (WEB-37). Neither notices a process that hangs while its container runs; the user stops that session.

**A run that ends.** The run closes, but its job still has its `on_exit` hooks to run. So the service keeps the run's record,
marked as closing, until the job has ended or is taken as ended (JOB-12), and until then takes `jobs` and `job` from the run's
executor, and `exit_wait`, `runtime` and `register_container` from the run's agent and plugins (SVC-31); every other op about
the run is refused. A daemon that restarts meanwhile takes the closing run back with the open ones, for its executor to
connect to, but does not open it again: `hold_run` answers `not_found`. `close_run` answers once the job has ended.
The executor's container ends by itself then; it has up to 17 s for it before it is removed, so that what the job left has its 5 s (JOB-11).
A run may be resumed meanwhile: that is another session, whose job waits (SBX-26), but whose container, network and secrets are there at once. So all of these are named and labelled by
the session (`claude-sandbox.session`, beside the run and the `HOME`), and what the end of one session removes is never the next one's (SBX-33, NET-07).

**A session's holder** has the token of `holder@<session>` in a secret of the run's container, which it reads before it starts
the run's process. Its one op is `hold_session {session, end}`, a stream and the only op of a holder: `end` is the byte its output
reaches, and the first answer, `{"from": <byte>}`, says from which byte on to send it. Then the holder sends lines on that
connection, `{"o": <base64>}` for what the process prints and `{"exit": <status>}` once it has ended, and gets the event
`{"have": <byte>}` for what the service has put into the session's log (it keeps the rest itself, SBX-27), and the events
`{"in": <base64>}`, `{"size": [rows, cols]}`, `{"eof": true}` and `{"hangup": true}`; `{"end": true}` tells it that its exit is
taken. The service keeps no process ID of a session, and removes nothing by a name that another run may have (INST-147). To stop a session it has the
holder hang up its process: the run's process then closes the run, which takes the containers tied to it along, its agent's among them (SBX-14), and what the run has of its own goes last (SBX-33). A holder that is away is told when it is back. A restarted service waits 30 s for the
holders of the sessions it keeps, and shows those sessions as running meanwhile (SBX-28).
A holder that is refused (SBX-29) hangs its process up itself and gives it 75 s, enough for the run's exit hooks. Its container is removed earlier only once the run has closed and its job has ended (SBX-33), when nothing is left to wait for.

<a id="a-prompt-on-its-way"></a>
**A prompt on its way to the agent** (SBX-44, SBX-45, SBX-52). The way has five hops (service, holder, the run's process, the service again, the agent's container), so the two ends settle it between them, and no hop in between has to:

| | |
|---|---|
| the service numbers | each line it sends a chat's bridge carries `n`, counted from 1 in each session. It keeps the line with the session's conversation (`lines`), saved before the driver is answered and before the line goes, until the bridge says it has it. A prompt that cannot be saved is refused (`failed`) and leaves nothing behind; another command (an interrupt, a model picked) then goes once, without a number, so that an agent can be interrupted though the disk is full |
| the line carries its digest | the SHA-256 of the rest of the line, in front as a first `"n"`, which the real `n`, last in the line, overrides for any JSON parser: `{"n": "<digest>", "type": "prompt", …, "n": 7}`. The run's process hands input on in pieces, and with one doubled or missing inside a text the line would still be valid JSON: a kill in the middle of a large prompt gave the agent a corrupted one |
| the bridge confirms | `{"type": "got", "n": <the last it took>}` for each line, in `commands()` of `chat-wire.mjs`, one place for every agent. It takes only the line after the last it took, and only whole: one it has already is confirmed again and dropped, one that comes too early or damaged is answered with `got` of the last |
| the service sends again | every line not confirmed, from the first on: as the holder connects anew, once as a `got` says that one is missing, and after 10 s without one while the agent is ready. Those 10 s double each time while the agent says nothing at all, so that a frozen one is not sent a big prompt hundreds of times; whatever it says sets them back |
| the page is told | a `user` event has `queued` until its line is confirmed, as one written before the agent was ready has it. Then whoever listens gets `{"type": "sent", "id"}`, and the event moves behind what came meanwhile; if the session ends first, `{"type": "undelivered", "id"}` before the `exit`, and the event has `undelivered` in place of `queued`. The page says "Waiting" 2 s after it was accepted, and "Not delivered" (WEB-333) |
| the session ends | what was not confirmed is not delivered. The run's next session takes it over with the prompts that waited (`carry()`), under numbers of its own, and is saved with them before the old one is forgotten; a service that starts and finds both drops the old one. So a kill in between loses none and gives none twice |

- **Who keeps a prompt.** The service alone. A holder and the run's process have in memory what they are handing on, and it goes with them; the service's copy counts until the bridge has confirmed. The holder keeps output, never input (SBX-27).
- **Which bridge confirms.** A bridge says so in its `hello`, `"confirms": true`, which `chat-wire.mjs` adds for every agent (`ready` may come before a bridge reads its first line). The service numbers the lines of such a one alone.
- **A line cut short** by a service that went is one the bridge cannot read, with what follows on it: it drops that, and what is missing is sent again.
- **The one gap.** Where a run's process is killed while a confirmation is on its way, the resumed session gets that prompt again: it counts as not delivered though the agent had just taken it. No bridge takes a prompt twice within a session, and none is lost. SBX-44 promises "none twice" for the session, and SBX-45 says what comes after it:
  a prompt twice is better than one lost.
- **Resumed in a terminal** (SBX-52). A terminal session has no conversation to hand a prompt into, and the old session goes with its conversation as the run is resumed. So the prompts are kept for the *run*, not by the terminal session: in the sandbox service's collection `undelivered` ([What each service keeps](#what-each-service-keeps)), by the chat that ended without them, written before the terminal's session
  is and before the chat's goes. The run's next chat session starts its conversation with them, marked `undelivered`, and does not hand them on: the user went on without them, and can send one again. Once that session is kept, the collection lets go of them, as it does when the run is deleted for good.

`got` comes with the process's output, which is never lost (SBX-27), so a line is confirmed for good. What is typed into a terminal session has no bridge: a service that stops hands each holder what it has for it, a deleted session's too, for 2 s at most, before it ends the connection. All that a daemon does as it stops has to fit into the 10 s Docker gives a container, whatever its clients do meanwhile.

**Page commands and servers.** The driver interface asks for them with the names of the run, the plugin and the command
(SBX-22, SBX-23), never with a command line; the ops are in the table below. The answer to a server's says where the driver
reaches it, `{"host", "port", "secret"}`. The web UI's container is on VS Code's network with VS Code's
container alone, so no process of the host reaches it, nor it the host (SEC-131). Its secret stays all the same (SEC-114): that nobody else is there is the network's word alone. A
server outlives a restart of the web UI server.

**The mirrors of runs that are over** (MIR-11) the sandbox service removes itself as it opens a run: it knows which runs have a
session. `volume.remove` takes what a user of the agent's own containers wrote there too (RTM-11).

<a id="asking-for-the-runs-container"></a>
**Asking for the run's container.** `run_container` answers `{"ok": {"name": …}}` at once and then sends what comes, in its order:

| The service's events | The run's process's lines |
|---|---|
| `{"build": <base64>}`: what the image's build prints, as it prints it | `{"in": <base64>}` |
| `{"started": true}`: the container is there, started now or before | `{"size": [rows, columns]}` |
| `{"out": <base64>}`, `{"err": <base64>}`: its outputs, each from its own byte of `start` on; a terminal's one output is `out` | `{"signal": <number>}` |
| `{"took": <n>}`: the container has the first `n` lines `in` of this connection. A service that stops says it once more as its last event; what it had not taken the run's process sends the next service, so that no input is lost or doubled | |
| `{"exit": <status>}` or `{"failed": {kind, message}}` (a hook stopped the run, the build or the start failed), then the stream's end | |

It waits for the job's host stages itself. Asked again, it does what is still to be done: nothing is built or started twice, since the service keeps with the run that
it made the container; one that is there is started or attached to, and one that ended is heard to its end. A stream that ends without `exit` or `failed` means that the
service went: the run's process asks again each second, with what it has of each output. It hands on no end of input ([why](#no-end-of-input)).

**One run id, one run at a time** (INST-147, INST-148). The agent's container is named `sandbox-<RUN_ID>` after the run id alone, as are the home copy, the mirror and the run's record, while a run is its run id and its project, project
group or directory (INST-01). So two runs with one run id are two runs, each with a session and an id on the services of its own, but they are never open at the same time:

| The other run of that run id | The one that opens |
|---|---|
| is open, its container running or not made yet | is refused in `open_run`, before it has a job, a plan or a record: `the container sandbox-<RUN_ID> runs already: it is another run's`. An open run claims its run id, in one step, so of two that open at once one is refused. The container alone would be too late a sign: the hooks and the image's build come first, may take minutes, and already write into what the other has |
| has closed and still ends | is opened, and its job waits until that has ended, after a restart of the service too |

A refused run owns nothing of that name: neither its end nor a stop of its session removes what the other has. A run opened without an executor has no job, and claims nothing.

**What the driver asks for beside the sessions and the run**: more ops of the driver alone, each with its wrapper in the service client.

| Op | Takes → answers |
|---|---|
| `records` | `op`, `args`: a `record.*` operation of the [storage port](#the-storage-port) with its fields, passed through as `runtime` passes the runtime port's, for the collections `run-records` and `offers` alone → the port's answer, or its error's kind and message; any other collection or operation is `refused` (SBX-17, SBX-18) |
| `sweep` | nothing → a stream: its first answer says that the caller holds the sweep, until its connection ends; a second caller meanwhile gets `conflict` (SBX-19) |
| `sweep_requests` | nothing → a stream, the sweep's container's, which lives as long as it: `{"sweep": id}` for each sweep that somebody asks for (SBX-55) |
| `sweep_said` | `id`, `line` or `exit` → nothing: what the sweep prints, and how it ended |
| `sweep_now` | nothing → a stream of `{"line"}`, last `{"exit"}`: run.sh's `--sweep-runs` (SVC-61) |
| `settings` | what [the worker `settings`](#the-settings-worker) takes → what it prints, its error's kind and message (USR-19) |
| `run_plugins` | `run` (a run's id on the services) → the names of the plugins the run started with, from the `ENABLED_PLUGINS` its `open_run` was given, or `null` where no such run is open; nothing else of the run's environment, which holds its secrets (WEB-305) |
| `declarations` | `run`, `wait` (seconds, at most 60) → `{credentials, providers}`, what the run's plugins and agent declare (CRED-13), once its job has loaded them; `null` until then; `failed` with why where one could not be loaded, or the job ended first |
| `go` | `run` → nothing: the run is open on the services its hooks call, which may run now (SBX-01) |
| `host_stages` | `run`, `wait` → `true` once the job's host stages are done, `null` until then; `failed` with why where a hook stopped the run. The run's process asks for it before the first mints, which come after the host stages and before the image's build (TOK-09) |
| `run_container` | `run`, `tty` (whether the run's process is on a terminal), `size?` (`[rows, columns]`), `start?` (`{out, err}`: the bytes it has of each output, as `workload.attach` takes them), `known?` (the plan's, INST-136: `{projects, groups, projects_dir, files}`: the names there are, `null` for those that cannot be read, where the projects' files are, and of a project whose file is elsewhere whether it is there; the service goes by the last it was told) → [a stream both ways](#asking-for-the-runs-container) (SBX-03, SBX-10, SBX-31) |
| `runtime_ready` | nothing → whether the runtime answers (after a boot it may take a while); which one is the service's own to choose (RTM-02) |
| `remove_container` | `container` → whether there was one, removed now, running or not: what stops a run whose process cannot |
| `page_command` | `run`, `plugin`, `name`, `arg?` → the JSON the command prints (SBX-22) |
| `page_server` | `run`, `plugin` → where the driver reaches the server, `{"host", "port", "secret"}` (SBX-23) |
| `hand_plan` | `plan` → `{session}`: the plan of [a run without a session](#a-run-without-a-session), for its `open_run` to name. The tests' alone |

The run's job has five of its own, as the run's agent: `declared` (`credentials`, `providers` or `error`: what it loaded), `go_wait` (`wait` → whether its hooks may run: `go` was said, and the mirrors
of runs that are over are gone, MIR-11), `turn` (`owner?`, `label?`, `siblings?`: whose hooks run now, so that what they pass is known as theirs), `staged` (`error?`: the host stages are done, or stopped)
and `exit_wait` (`wait` → whether its exit hooks are to run).

<a id="what-a-plugin-may-ask"></a>
**What a plugin may ask of the runtime port** (SBX-11, SBX-40..SBX-43). `runtime` passes on the operations on workloads and images and
`runtime.info`. It refuses those on networks, volumes and secrets and the two streams, and it and `register_container` refuse a workload that
names `networks`. The request's fields are checked first (RTM-03), so a wrong field is named as such. A plugin says of its container only
that it is to have a way out (`outbound`) or that the web UI is to reach it (`served`: a demo, VS Code), both in the spec of `register_container`; the sandbox service makes the networks, for that container
alone (NET-03, NET-04), so no plugin puts a container on another run's network (NET-05) or makes one of its own.
In place of a stream a plugin asks `workload.inspect` and `workload.log` again, and has its input taken by `workload.exec`.

Volumes and secrets a plugin has through the helpers alone: `plugin_volume`, `workspace_mirror`, `pass_volume`, `pass_data_dir`, `pass_files`,
`put_credential`. Their operations are refused for its own volumes too (SBX-41): the sandbox service makes one, and removes it when the run is deleted for good
(SBX-37), and a hook is told no path of the host (MIR-08). In the `mounts` of a container it starts, by `runtime` or `register_container`, a plugin or
the agent names only what it was handed (SBX-42):

| Source | Handed by | Mounted |
|---|---|---|
| `plugin/<itself>/<RUN_ID>/<name>` | `plugin_volume(name)` | as it says |
| `workspace/<RUN_ID>` | `workspace_mirror()`, to each plugin that asked | as it says |
| `home/<the run's agent>/<RUN_ID>` | the agent service (`agent_home`, `agent_home_spec`), which the sandbox service does not see: known by its name | as it says |
| the volumes and secrets in a spec, each with the `path` or `keys` it has there | `plugin_spec(…)`: what that plugin passed for the containers beside the sandbox, and the project's data | writable only where it is there, so the project's data never (SBX-09) |

Everything else is refused, whether it is there or not: another run's, a volume another plugin did not pass on, a service's secret, and
`credentials/<run>`, the plugin's own run's among them. The service keeps with the run what it handed to which plugin, so a page command or server, which has the plugin's
identity, may mount what its hook was handed. `sibling_pass` refuses what the helper it names refuses (PLG-71), so nothing becomes
"handed" by being passed on. What today's plugins and agents mount in containers of their own, from part 4.1 on:

| Who | Mounts |
|---|---|
| dev-server's demo | the mirror; what the sibling plugins pass (ca-certs' certificates, the project's data read-only; upstream-proxy's `routes`, a secret); with `agentHome`, the home copy |
| VS Code's container | the mirror; its volume of its own; its settings, a secret: its hook passes them with `sibling_pass("pass_files", …)`, its page server takes that mount out of `plugin_spec("vs-code")`, and leaves out the project's data, which is in every such answer (WEB-142); its server's program (`/opt/vscode`), a second secret the hook passes, since the plugin's directory is in the host image and nowhere on the host |
| gcp-vm, git-workspace, data-mounts, virtualization, the agents | none: they start no container that names mounts. gcp-vm's broker is a process of its own (`start_process`), whose one mount is the sandbox service's secret; data-mounts passes the project's data and an agent its home copy to the run's container (`pass_data_dir`, `pass_volume`); git-workspace asks for `workload.exec`, virtualization for `runtime.info` |

**No path of the host.** A mount's source is a volume or a secret and nothing else (RTM-19), so a request that names a path is refused by its field, before anything is looked up (RTM-03), and no helper takes one (SBX-08). A path would get past SBX-42: it could name the service key,
or a volume by its place. SVC-88 has the tests fail on host code that names one.

**Names, labels and images** (SBX-46, SBX-51, SBX-53, SBX-54). A plugin gives no container a name or a label by which the sandbox finds its own, and no image such a label, since each container of the image has it:

| | The sandbox's own |
|---|---|
| names of containers | `sandbox-<RUN_ID>` (6 hexadecimal digits, and nothing after them); `claude-sandbox-run-…`, `claude-sandbox-executor-…`, `claude-sandbox-plugin-…`, `claude-sandbox-sign-in-…`; `claude-sandbox-<service>-<n>` |
| labels | `claude-sandbox.` followed by `owner`, `kind`, `service`, `session`, `run`, `home`, `container`, `tied`, `log`, `mounted`; on images `inputs`, `agent`, `name`, `file`, `host-image` and `arg.…`; `com.docker.compose.project` where its value is the stack's project, `claude-sandbox` ([why](#whose-a-container-is)) |
| names of images | `claude-sandbox-host`, which the services run after the next boot, and `claude-agent`, in every spelling Docker takes for them. A plugin's image is called `claude-sandbox-<name>`, with a tag or without, which Docker takes for nothing else |

It builds an image from a `recipe` alone, since a `context` is a directory the *service* sees, the service key's among them, and removes none.

An image's labels are Docker's to say: how a recipe is read may change, and a base image brings its own. Six ways were found past a check that read the recipe as Docker's builder does. So the rule rests on the image that was built:

| Step | What the service does |
|---|---|
| the request | refuses what it can tell at once, with Docker asked nothing: a reserved name or label, a `context`, a reader of the recipe other than Docker's own (`# syntax=`, `BUILDKIT_SYNTAX`), a `LABEL` in the text that is reserved, has a name with a variable in it or is followed by `--` (`ONBUILD` too). A courtesy, not the boundary: it may let one through |
| the build | takes the turn over the image's name, in its memory, from before the build until the labels were looked at. Docker names an image as the build ends, before anyone can look. A container asked for by that name waits for the turn |
| the image | reads the labels it has, inherited ones included, and its names. With one of the sandbox's among them it removes the image and answers `refused`. The runtime port cannot take a name away, so each name is given to an empty image first, and that is removed |
| each container of a plugin's or the agent's | looks at its image first, by name or by ID, whoever built it, unless it is one of the sandbox's own images: so what a failed build or a killed service left starts nothing. `claude-sandbox.inputs` alone is no matter there, since no container is found by it |

- **What it costs.** A refused build takes the name from the image that had it before. A recipe cannot build on the agent's own image, whose labels it would inherit.
- **With a broker of before part 4.3b1** a refused image loses its name and stays on the disk until it is pruned by hand; a newer one removes an image without a name that it built for that user.

The services' containers are the user's too, so a plugin or the agent also reaches its own run's containers alone (SBX-43): the agent's container, `sandbox-<RUN_ID>`, and those tied to the
session, whichever plugin registered them. The sandbox service knows both by name and compares before it asks the port, so a container's ID in place of its name
finds nothing. A tie is to the container the service started, known by its ID, not to the name for good: once that container is gone, a later one of its name is not the run's. `register_container` with the name of a container that the plugin
did not register (a service's, say), there before or come just as Docker is asked for the new one, fails, reaches it at no moment and removes nothing (SBX-13). While a container is being started the record has, in place of the ID, a random label it is started with (`claude-sandbox.tied`), so that a
service that was killed meanwhile finds and removes its own half-started one, and never the one that had the name (SBX-48). Of any other container Docker is asked nothing that names it, not even an inspect. Any other is answered as one that is not there, since a refusal would say that it is. Among the others are the services'
containers, which hold the service key, and the run's container and its executor's: they hold the driver's token and the plugins'. So is a container started with `runtime("workload.run", …)`, which is tied to nothing:
one that is to be asked for later is started with `register_container`. Today's callers stay within it:

| Who | Asks | Of |
|---|---|---|
| git-workspace's `changes.py` | `workload.exec` | its run's agent container |
| dev-server | `workload.inspect` | its run's agent container, until it runs; its demo, which it registered |
| VS Code's `vscode.py` | `workload.inspect`, `workload.log` | the container it registered: its address, and the line it prints once it listens; `not_found` it takes as ended |
| gcp-vm | `workload.inspect`, `workload.log` | its broker's container, which it started with `start_process` |

**Containers tied to a session** (SBX-13..SBX-16, SBX-38, SBX-48): VS Code's, dev-server's demo and gcp-vm's broker. A plugin registers one with
`register_container(spec)`, from a hook or from a page command or server of the run (SVC-67), or starts a program of its own in one with `start_process`;
the service starts it, keeps its name with the run, and removes it when the session ends, or as it starts again where
the session ended meanwhile. A name is tied to one run at a time, whoever asks for it: of the agent's container under the lock over the names (INST-147), and of every
other (SBX-46). What is removed is asked for by its ID (SBX-48), the agent's container too. A program that lasts as long as its container (`vscode.py`) asks for it with
`runtime("workload.inspect", …)` until it has ended.

### The delegation service and the orchestrator driver

```
 orchestrator run's container                          delegation service (L3)
   orchestrator-mcp ── over the agent's network ─────►   container@<run>, by its key; the tool and its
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
         holder · a run's agent container · a container beside it)
   │  the service client (src/interfaces/service, layer 4: standard library only; on the host and in the
   │  images), each service's typed wrappers on the service interface's client half
   ▼  TLS 1.3 over TCP, its key made from the caller's token; inside it one JSON line a request
 {"v":2,"op":"put","args":{"name":"vm-key","data":"…"}}
   → {"ok":…}  |  {"error":{"kind":"refused","message":"plugin:gcp-vm@<run> may not call forget_run"}}
   stream:  {"ok":<snapshot>}  {"event":…}…  {"end":true}            tunnel:  {"ok":…}, then bytes both ways
   ▼
 server half (src/services/interface/server, layer 3): every service daemon is built on it
   ├─ its port, on its container's networks · the handshake · hello · ping · ops typed, args validated before the op runs
   ├─ errors: bad_request · unknown_op · refused · not_found · conflict · too_large · timeout · failed
   ├─ callers: the identity whose key the connection was made with (HMAC under the user's service key), whatever
   │  network it comes over; each op declares its callers, a refusal names caller and op
   ├─ runs: open_run (id, environment, what the service needs) · hold_run (a stream) · close_run · forget_run;
   │  a run's state goes when it closes or no connection has held it for 8 to 10 s; taken back on restart, where one
   │  holds it again within 30 s
   ├─ its state: a namespace of the storage port, its open runs' records among it (SVC-37) · what a run's
   │  containers get from it: secrets and volumes of the runtime port
   └─ jobs: a service hands each to the executor connected to it (a stream op of the executor's), and gets back what
      it printed and how it ended; it starts no plugin or agent code itself
```

**Finding a service.** The entry for its name in `CLAUDE_SANDBOX_SERVICES` (`sandbox=127.0.0.1:17810,poll=…`), else `127.0.0.1` and
its manifest's `port`. There is no discovery service: the names are few and fixed. On the host the default is right for run.sh, since the
sandbox service's port is published there, and no other service's is; in a container the sandbox sets the variable to the services' names
(`sandbox=sandbox:17810,…`), which Docker's DNS answers on each of the container's networks. The variable is for callers alone: a daemon listens at its
manifest's port on every address of its own container, since a name leads to one network of it (SVC-12, SVC-71). run.sh takes the variable from its shell (INST-92).

| Service | `port` | | Service | `port` |
|---|---|---|---|---|
| `sandbox` | 17810 | | `credproxy` | 17814 |
| `agent` | 17811 | | `delegation` | 17815 |
| `credentials` | 17812 | | `poll` | 17816 |
| `plugin-data` | 17813 | | | |

This name is `name` in the service's `service.json` (SVC-02); what is called after the service is made from it: its key in the compose file and `claude-sandbox-<name>` in
the journal (STK-11).

**A connection** begins with the handshake, then `hello`. The answer is `{service, v, ops}`: `ops` gives each op's `args`
(each with its `type` and whether it is `required`), whether it is a `stream` or a `tunnel`, and its `callers`. The polling service's
`hello` takes `settings_dir?` and `projects_dir?` too (POLL-22). One that has not done its handshake 10 s after it was opened is
ended, by either side, however it spends them (SEC-98, SEC-102); one that has is never ended for being idle.

<a id="the-handshake"></a>
**The handshake.** TLS 1.3 with an external pre-shared key and an ephemeral key exchange (`psk_dhe_ke`), which Python's `ssl` has
from 3.13 on (`set_psk_client_callback`, `set_psk_server_callback`), so there is no certificate, no file and no dependency:

| | |
|---|---|
| the key's identity | the caller's: `driver`, `plugin:gcp-vm@<run>`, … It crosses in the clear, and is no secret |
| the key | HMAC-SHA256, keyed with the 64 hex digits that end the identity's token (as text), of the service's name: its 32 raw bytes, not their hex digits. The service works it out from its service key; a client from its token. Another service's key is another key, so a connection passed on to the wrong service fails |
| both halves | TLS 1.3 alone. The client takes no certificate: it asks for one to be verified (`CERT_REQUIRED`) and trusts no authority. Without that, a server with any certificate and no key is accepted: tried, and it was sent the request |

A request is `{"v":2,"op","args"}` and nothing else: a `token` in it is a field like any other the wire does not have, and is refused
as `bad_request` (SVC-19). A run's containers call as everyone does, with the handshake: no
service has a unix socket (SVC-12), and what a container sends to a route goes through a tunnel (SVC-87).

It replaces stage 3's `proof` over a nonce, which could be passed on: whoever took a service's port while the service restarted handed a
client's `hello` to the real one, its proof back, and was sent the token. Two smaller changes were weighed. Binding the proof to
the connection's addresses stops that relay, but the token still crosses: on a bridge network, a container beside the client with no
more than Docker's default capabilities drew the traffic to itself and read the token of each connection. It also fails where an address is
translated: the services' published ports show a daemon the network's gateway in place of the client, and so would
another runtime's service address. Signing each request instead of sending the token keeps the token, but leaves the
requests readable, and `open_run` carries the run's secrets.

**Runs.** Every service has these four ops, the driver's alone (the polling service keeps no run, so the driver opens none on it):

| Op | Takes → answers |
|---|---|
| `open_run` | `run`, `env`, and what the service needs of the run → `{dir, …}`; no process ID and no job command. Credentials: `credentials` (`[{owner, name, interval, timeout}]`), `providers` (`[{plugin, type, answers, gives}]`), and it answers `credentials`, the run's directory of them. Sandbox: `agent`, `plugins` (`[{name, sibling}]`), and `executor?`, the argv of the run's executor, which the driver interface names; without it the run gets no executor (tests) and no job; `session?`, the run's, by which the service knows its containers and the secrets with its plan ([left out by tests alone](#a-run-without-a-session)). Credential proxy: `user?`, the plan's `user`, by which it asks for entries, and for none but `entries` (CPX-09). Agent service: `agent_files?` (USR-17). Delegation: `starter?`, the environment the run's sessions get |
| `hold_run` | `run` → a stream that holds the run open as long as the connection lasts (SVC-76); `not_found` where the run is not open (SVC-78). The sandbox service's events are the run's job's output, `{"out": <base64>}` and `{"err": <base64>}` (SBX-20) |
| `close_run` | `run`, `why?` (the run's start was abandoned, and why: logged once, LOG-18) → nothing |
| `forget_run` | `run` → nothing; the agent service's: a list of what failed, `<agent>: <why>` each (AGS-12) |

The other ops of the services that have no table of their own here:

| Service | Op, its callers | Takes → answers |
|---|---|---|
| credentials | `mint`, the driver | `run` → `{credentials: [the names minted], said: what the mints wrote to their standard error}`: each timed credential for the first time (TOK-09) |
| | `put`, `remove`, a run's plugin or agent | `name`, `data`; `name` → nothing (CRED-02, CRED-03) |
| | `token`, a plugin or agent with or without a run | `type`, `which?`, and without a run `project` → `{token, why}`, one of the two `null` (CRED-11) |
| | `has_token`, a run's plugin or agent | `type` → whether a provider would answer, minting nothing |
| plugin data, a plugin with or without a run | `put`, `append` | `scope` (`run` or `plugin`), `key`, `run?`, and `data` or `line` → nothing (DATA-02, DATA-03) |
| | `get`, `list`, `remove` | `scope`, `key`, `run?` → the data, a text, or `null`; `scope`, `prefix?`, `run?` → the keys, or `{<run>: [keys]}` for a plugin without a run that names none; as `get` → nothing |
| | `runs` | nothing → `{<run>: <whether it is open>}` (DATA-13) |
| credential proxy, a run's plugin or agent | `serve` | `name`, `routes`, `env` → `{sandbox?, siblings?}`: for each kind of container its routes, `[{name, port, brief}]` (CPX-01) |
| | `stop` | `name` → nothing |
| credential proxy, a run's agent container and one beside it | `tunnel`, a tunnel | `name` (the route set's), `route` → nothing, then the route's HTTP (CPX-07) |
| delegation | `delegation_serve`, a run's plugin or the driver | `run?`, `max_sessions?`, `roles?`, `close?` → nothing |
| | `requests`, the driver | a stream: `{runs: [{run, env, starter, max_sessions, roles}]}`, then `{open: <run>}`, `{close: <id>}`, `{request: {id, run, op, args}}` and `{gone: <id>}` (ORC-295, ORC-299) |
| | `answer`, the driver | `request`, `part`, `last?` → nothing: the answer as JSON text, in parts of a line each |
| | the tools of ORC-55, the run's container | the tool's arguments → the orchestrator driver's answer |
| agent | `agent_auth_provide`, a run's plugin; `agent_auth_provided`, both | nothing → nothing; whether one did (AGS-01) |
| | `agent_home_handed`, the run's agent; `agent_home_spec`, a plugin | `entries`, texts → nothing; nothing → those entries |
| | `agent_home`, `agent_home_copy`, `agent_home_put`, `agent_home_remove`, `agent_home_prune`, the run's agent | nothing → the volume's name; `source`, `target`, `exclude?`; `path`, `data`; `path`; `keep` → nothing (AGS-02..AGS-04). A `target` of `.` is the copy itself: each name in the source replaces that name, and the others stay |

<a id="callers-and-their-tokens"></a>
**Callers and their tokens.** A token is the caller's identity, a `.`, and the HMAC-SHA256 of the identity under the user's
service key, which root's program makes and keeps ([the stack's secrets](#the-stacks-secrets), SVC-29).

An op declares its callers by the names in the second column; `poll` is any plugin's or agent's code without a run, a polling
job or not.

| Identity | Caller | Who | Gets its token |
|---|---|---|---|
| `driver` | `driver` | the driver interface, for every driver and a run's process | web, orchestrator and sweep: a secret of their containers, which root's program makes (SEC-99, SEC-124); run.sh: from the Docker broker, by `stack.token` (SEC-125); a run's process: from the sandbox service, a secret of its container (SEC-116) |
| `executor`, `executor@<run>` | `executor` | the user's and a run's job executor | the user's: a secret of its container, which root's program makes; a run's: from the sandbox service, a secret of its container |
| `holder@<session>` | `holder` | a session's holder | from the sandbox service, a secret of the run's container |
| `plugin:<n>@<run>`, `agent:<n>@<run>` | `plugin`, `agent` | their code for a run | from the service with the job; the executor hands it on in the environment, the run's job its several on a descriptor |
| `plugin:<n>`, `agent:<n>` | `poll` | their code without a run | the same |
| `container@<run>` | `container` | a run's agent container | from the sandbox service, a secret at `/run/claude-sandbox/token` (SBX-36) |
| `sibling@<run>` | `sibling` | a container beside it that takes routes | the same |

**What a caller sees.** A service that is not there: tried for 10 s, then an error naming it, its address and where its state and diagnostics are
(SVC-08). One that goes before it answers: the kind `failed`, saying the op may have been carried out, and no second try
(SVC-80). One that takes too long: `timeout` (SVC-81). What lasts (a run's hold, an executor, a holder, a driver's
stream) connects again every second. That the other end is gone without a word must be
noticed within 10 s on three kinds of connection: a run's hold, an executor's and a holder's (SVC-79). A tunnel must not go by that: its client may leave what it is sent unread for as long as it likes. One setting (`TCP_USER_TIMEOUT`) for every
connection once cut a tunnel whose client had paused, so a connection that becomes a tunnel gives it up; keepalive stays on.

<a id="the-runs-networks"></a>
### The runs' networks

```mermaid
flowchart LR
  host["host: run.sh, the browser"]
  subgraph stack["services (network services)"]
    five["sandbox · agent · credentials · plugin-data · poll"]
    two["credproxy · delegation"]
    drv["orchestrator · sweep · user-executor"]
    web["web"]
  end
  subgraph webui["the web UI's front"]
    ws["web-server"]
    si["sign-in"]
  end
  subgraph run["run R"]
    own["run's container"]
    job["its executor's container"]
    proc["a plugin's process (gcp-vm)"]
    agent["agent's container"]
    demo["demo"]
    vsc["VS Code"]
  end
  net(("internet"))
  host -- "127.0.0.1:17810, sandbox alone" --> five
  host -- "front: the published port, without --sign-in" --> ws
  host -. "front: the published port, with it" .-> si
  si -. "signed" .-> ws
  ws -- "web" --> web
  drv & web -- "services" --> five & two
  own & job -- "R-own" --> five & two
  proc -- "R-own" --> five
  agent -- "R-agent" --> two & proc
  demo -- "R-demo" --> two
  web -- "R-demo" --> demo
  web -- "R-vscode" --> vsc
  job & proc -. "R-own-out" .-> net
  agent -. "R-agent-out" .-> net
  demo -. "R-demo-out" .-> net
```

Each is made for one session of the run and removed with it (NET-01..NET-08): a resumed run has networks of its own while those before still go. The `R` of their names is the session. "Isolated" is a network that is not `outbound`: the
host has no address on it (RTM-08). The sandbox service labels each with its run and with its own `HOME`, so that a service that starts removes the
networks of its own runs that are not open (NET-07) and none of another installation's.

| Network | Kind | Members | Who on it, or on the way, could take a service's address or pass a connection on | What that gains |
|---|---|---|---|---|
| `services`, with the sandbox service's port on `127.0.0.1` | outbound | the seven services, the drivers, the user's executor; run.sh comes in by the port | any local user, who takes that port of `127.0.0.1` while the container is made anew; any local user can connect | nothing: without the key no handshake completes, and what is passed on stays encrypted (SEC-104) |
| `front`, with the web UI's port, and with `--bind` the demos' 32 | outbound | `web-server`; with `--sign-in` the sign-in in its place | any local user can connect; with `--bind` or a sign-in whoever reaches that address (SEC-130) | the web UI, as whoever opens it in a browser has it: without a login but for the sign-in's |
| `signed`, with `--sign-in` alone | isolated | `sign-in`, `web-server` | nobody else (SEC-133) | |
| `web` | isolated | `web-server`, `web` | nobody else (SEC-127) | |
| `R-own` | isolated | the run's container, its executor's, its plugins' processes, every service | the executor's and the plugins' containers, whose code is the user's plugins: with raw packets they can draw the traffic of the run's container, whose key is the driver's, to themselves | nothing, for the same reason. Before stage 4's handshake it would have been the driver's token |
| `R-agent` | isolated | the agent's container, credproxy, delegation where the run orchestrates, the plugins' processes that serve it | **the agent**, root in its container when it wants: it can pose as credproxy or delegation, or as the plugin's process, to the others there | nothing of a service: only `container@R`'s own connections run there, whose key the agent has anyway. The plugin's process reaches the services over `R-own` |
| `R-<n>`, one for each container beside the sandbox | isolated | that container; credproxy where it takes routes; the web driver's where it is `served` | the container itself | the container's own key alone; of the web UI nothing: the web driver takes no connection there (SEC-127), and what it sends is a request for that very demo, or VS Code's secret for VS Code. |
| the sign-in's, of no run | outbound | [an agent's sign-in's container](#an-agents-sign-in) | any local user can connect, and nothing listens there | nothing |
| `R-…-out`: the agent's, each other container's, the executor's with the plugins' processes | outbound | those containers | every local user can connect to what listens there (SEC-113) | no service is on it. What goes out to the internet is protected by its own TLS |

- **A container of another run** is on none of a run's networks, so it can take no address there. A service is on many, and a
  container with `net_admin` can reach it at its address on another of them (lab/027). That gains nothing: the key says who it is.
- **A network of its own for each container**, and an outbound one for each run rather than one shared by all with
  inter-container traffic off. The shared one needs the kernel module `br_netfilter`, and that it then keeps containers
  apart was shown nowhere (lab/029, inconclusive). That two bridge networks are apart was (lab/026).
- **What rests on an experiment without a real host.** lab/025 and lab/037 (a host's process cannot reach an isolated
  network, over IPv4 or IPv6) were confirmed on stand-in hosts alone. If a real host refutes them, a local user can connect to a service at
  one more address, as they can at `127.0.0.1` already, and the handshake refuses them. Nothing changes in the design. No design
  rests on lab/029, nor on lab/038's firewall rule, which the user decided against.
- **The host's own loopback** no container reaches, whatever network it is on (NET-09, CPX-10, USR-14, USR-15). The user has decided that a run whose route, proxy or credential's
  address lies there is refused at its start, with the remedy: let that program listen on an address of Docker's bridge too, and name it as `host.docker.internal`. A relay
  through the user's executor was weighed and not taken: it would open the host's loopback to a container. A job without a run does not reach it either, being in the user's executor's container (USR-25); `./install.sh` alone is on the host.
- **The web UI's container** is on the networks of the containers that are `served`, to which the sandbox service connects it as it does a service (NET-06), and takes connections from [the web server](#the-web-uis-container) alone.
- **A demo is found by its container's name** on the network it shares with the web UI's container, asked for with a dot at its end, so that it is tried with none of the host's search domains; the dot alone does not keep it from the host's name server, [`ndots:0`](#a-name-that-nobody-has) does. After a crash the name leads to nothing until the demo is there again, where an address could have become another
  container's: the window that stage 4 accepted is closed (WEB-249, SEC-112).
- **32 ports for the demos of `--bind HOST`** (WEB-331): a container cannot have a port published later, so the stack publishes 17840 to 17871 from the start, and only then, at the web server, which passes each connection on to the web driver's port of the same number, where one listens while a demo has it. A 33rd demo at once has no port, and its link says why. On loopback and behind the sign-in the demos go by their names and need none.
- **Cost of a start**: at most 7 networks and about 10 connects, 1.5 to 2 s one after another by lab/031's figures (0.06 s and 0.15 s each),
  less where they are made side by side.

<a id="the-web-uis-container"></a>
### The web UI's containers

```mermaid
flowchart LR
  b["browser"]
  subgraph front["network front"]
    si["sign-in: oauth2-proxy, with --sign-in alone"]
  end
  subgraph webui["networks signed and web, isolated"]
    ws["web-server: nginx, the pages"]
    web["web: the web driver"]
  end
  svc["the services"]
  run["demos, VS Code"]
  b -. "with --sign-in: 4180" .-> si
  si -. "signed" .-> ws
  b -- "without: 8787, with --bind also 17840 to 17871" --> ws
  ws -- "web: all but the pages" --> web
  web -- "services" --> svc
  web -- "R-demo, R-vscode" --> run
```

**The router is the web server.** One nginx hands out the pages and passes everything else on (WEB-340). The user asked for the web server apart from the web driver, and for a router in front of both as a maybe:

| | One program for both, as chosen | A router of its own in front |
|---|---|---|
| containers, images | one fewer; one image of ours | one more, and one more image to pin and to fetch |
| what the split would keep apart | | two programs without a secret, of which one hands out files that everybody may have: nothing |
| what a request passes | web server, web driver | router, then either: one more place that knows about time limits, WebSockets and long answers |

**Why nginx**: its official image serves files, passes WebSockets on, and passes a range of ports on as they come with its `stream` module, in one line for all 32. It runs as any uid on a read-only root without a capability. (Tried on Engine 29.10.2 with nginx 1.30: pages, a WebSocket, a demo's name and a
port of the range through to a stand-in for the driver, which was found again within 2 s of being made anew at another address.) Caddy's image passes on HTTP alone; Traefik's serves no files.

**Where each thing that the one server did for every request is now:**

| What | Where | Why there |
|---|---|---|
| the pages and their files | the web server | |
| the content policy of `/page`, the one security header there is (SEC-84, SEC-85) | the web server, beside the page | a web driver started from a checkout sets the same: one file holds it for both |
| which requests are a demo's | the web server knows a demo's name by its form alone, and passes it on whatever the path, so that it answers none with a page (SEC-112) | it knows no runs and no options |
| the check of the Host and the Origin (WEB-242, SEC-75) | the web driver, for all that reaches it | the names come from the options, and what is to be kept safe is behind it. A page handed out under a strange name is the same as for everybody and can ask the API nothing |
| the relay of the demos, by name and at the 32 ports (WEB-330, WEB-331) | the web driver; the web server passes the ports' connections on | it alone is on the demos' networks and knows which are live |
| the sign-in's cookies taken out, before a demo and before VS Code (WEB-22) | the web driver, as it relays | there it is said once, for each thing that is a run's |
| VS Code's secret (SEC-114) | the web driver | it has it from the sandbox service, and nobody else has |
| the sign-in | `sign-in` | |

- **Who can connect to what.** The web driver binds its ports to the interface of `web` (`SO_BINDTODEVICE`, which a process without a capability may): an address alone would not do, since a container with `net_admin` on a shared network could route to it, and `services` is a network that the host's processes reach. The web server needs no such thing: it shares no network with a run or a
  service. With `--sign-in` it is not on `front`, so that not even a process of the host gets past the sign-in (SEC-133). `signed` and `web` are made as [isolated networks](#the-runs-networks) are; their blocks of addresses are the next below that of `services`.
- **What is published**, on the host alone or to others, says STK-10 and SEC-130. No firewall rule keeps another local user out, and no secret rests on one: without `--sign-in` every local user has the web UI, as ever.
- **What of the sign-in goes further than `sign-in`**: not the client's three values, nor the TLS key. The cookie that it gives a browser comes along with each of that browser's requests to the web server and the web driver, as until now, and ends there (WEB-22).
- **The web driver made anew** has another address. The web server asks Docker's resolver for its name again every few seconds, and answers 502 meanwhile (WEB-342).
- <a id="a-name-that-nobody-has"></a>**A name that nobody has** (WEB-342, WEB-249, SEC-127). Docker's resolver passes a name that no container has on to the host's name server, from every network that leads out, with a dot at its end too. One that answers every name (a captive portal's, some providers') would be handed the request with its cookies while a container is made anew (tried on Engine 29.10.2). So `web`, `web-server` and `sign-in` have `dns_opt: ["ndots:0"]`,
  with which Docker keeps a name without a dot inside to itself. Not `ndots:1`, with which a name without a dot at its end goes to a search domain first.
- **A WebSocket to a demo that is gone** is answered 502 like any other request (WEB-249); 403 is for a Host or an Origin that is refused (SEC-75).
- **What nginx answers itself** beside the pages: 400 to a path that is not valid, which it has to read before it can pass it on (WEB-340), and 502.
- **A proxy to the internet** (STK-36). oauth2-proxy takes one from its environment alone, so root's program puts the proxy variables of the environment file there, as it does the log level of the services. It is the one place where a line of that file can be read in a container's definition, by root and the `docker` group: a password in a
  proxy's address too. The user decided so.

### What crossed into a container before stage 4

The inventory stage 4 was cut from: every host path, socket, port and process of the host that a container or a run had, and what becomes of it.

| Before | Where | In stage 4 | Part |
|---|---|---|---|
| `/run/credentials` | the credentials service's directory | a secret, `secret.put` | 4.1 |
| the agents' homes: `/home/node/.claude`, `.copilot`, `.dsh` | the agent service's directory | a volume, `pass_volume` | 4.1 |
| `/workspace` | the mirror in `~/.agent-workspaces`, made by the run's job | a volume, made and removed by the sandbox service | 4.1 |
| `/data`, in the demo too | `~/.local/share/claude-sandbox/data/<project>` | a volume | 4.1 |
| `/opt/ca-certs` | the host's directory of certificates | `pass_files`; read for the plan (`hostFiles`, USR-03) | 4.1, 4.2 |
| VS Code's data and `settings.json` | the plugin's own directory | a volume of the plugin's (SBX-37), `pass_files` | 4.1 |
| the agent's, the demo's network: Docker's shared `bridge` | containers of all runs and users reached each other | an outbound network each | 4.1 |
| `auth.json`, its files, `~/.claude.json`, the logins, application default credentials, read by hooks, mints, providers and the proxy | the user's own files | the run's plan (USR-03, USR-11); jobs of the user's executor (USR-04) | 4.2 |
| the catalog's files (poll, credentials), looked at for changes | the settings and projects directories | `user-files`, a worker of the user's executor | 4.2 |
| the holder's writes to its session's log and exit | the sandbox service's namespace | over the holder's connection | 4.2 |
| the container program, `build.lock`, the starter's environment in `/tmp` | the run's process | the sandbox service builds and starts; the plan | 4.2 |
| `/dev/net/tun`, `/dev/kvm` and its group, looked at by vpn and virtualization | the host's devices | `runtime.info` (RTM-05, there since 4.1), which the hooks ask (VPN-06, VIRT-06, VIRT-09) | 4.2 |
| the host's name in the gcp-vm broker's label | `gethostname()` | `SANDBOX_HOST_NAME`, a variable of the plan (USR-10), so that VMs of before are still found (VM-83) | 4.2 |
| holders, the run's process, executors: processes in systemd scopes | the sandbox service's daemon | the run's containers | 4.3b2 |
| `openssl`, `ssh`, `openconnect` of the host | hooks and mints | `hostPackages` of the host image | 4.3a the image, 4.3b2 its use |
| the services on `127.0.0.1`, for containers | `wire.HOST`, SEC-96 | their names on the run's networks | 4.3b2 |
| `/run/credential-proxy/<set>` | the route sets' sockets | tunnels; the forwarder listens on the same loopback ports | 4.4 |
| `/run/delegation` | the delegation service's socket | the agent's network | 4.4 |
| `/run/gcp-vm/vm.sock`, and the broker, a child of the run's job | `pass_socket`, `token_fd` | `start_process(serves=…)` | 4.4 |
| `/opt/vscode`, the plugin's own directory, mounted into VS Code's container | the checkout | a second secret the plugin's hook passes with `sibling_pass("pass_files", …)`: in the executor's container the directory is the image's, which the host has nowhere | 4.3b1 |
| the page server's socket, mounted into VS Code's container | `sessions/runs/<run>/pages` | a port on VS Code's network with a secret | 4.4 |
| the demo's port, published on the web UI's address | `ports` | the web UI server relays (WEB-330, WEB-331) | 4.4 |
| `pass_port`, which no plugin uses | `ports` | removed | 4.4 |
| `data.path`, for ssh | the plugin data service's working copies | the broker, a process of the run's executor's container, writes the file under that container's `/tmp`; from part 4.4 on under its own's | 4.3b2 |
| git-workspace's `changes.py`, run in the mirror | the run's executor | in the executor's container, without the mirror: it runs git in the agent's container (SEC-12); from part 4.3b1 on in an empty directory, on the host still (MIR-07) | 4.3b1, 4.3b2 |
| a loopback port in the agent's container: the forwarder, the metadata server, `dnsmasq` | the container's own | stays | |
| `host.docker.internal` | the host's own services | stays: the agent's use of the host's services is wanted (DEV-68) | |

<a id="the-update-to-part-43b2"></a>
**The update to part 4.3b2** ended the sessions of the version before, whose processes were the host's and could move into no container. install.sh did it, and install-host.sh warned of it. The [migration script](#migrations) does all of it since step 5.14, in one place and in order.

<a id="the-steps-of-part-43b2"></a>
**The steps of part 4.3b2**, both built. The first stood on its own, with everything still running where it did, and was a pull request of its own (#544), which kept the second (#547) to the move itself:

| Step | What | Requirements | To update to it |
|---|---|---|---|
| 1, built | root's side and what part 4.3b1 left open: whose a container is, in the sandbox service, the broker and `stack.py`; the services' containers that hold back neither the build cache nor Sysbox; the warning to a second user; a prompt not delivered to a run resumed in a terminal; the drivers' units restarted | SBX-51 (Compose's label), SBX-52, SEC-119, SEC-121, STK-18, INST-15, INST-39, INST-41, INST-108, INST-151, INST-152, INST-154 | `install-host.sh`, then `install.sh`; sessions run on |
| 2, built | the move: every other requirement of the part. It could not be cut further ([why](#host-processes)). And two gaps of step 1 on root's side: a container with the number 0, and a Sysbox whose installation was cut short | the rest; SEC-121 (numbers from 1 up), INST-153, INST-155 | `install-host.sh`, then `install.sh`, which ends the sessions |

What it costs is one more run of `install-host.sh` for whoever follows the integration branch; an installation of the default branch runs it once either way. The template's version goes up with each step, in the first though nothing else of the file changes, so that `./install.sh` asks for root's new broker and `stack.py` (STK-09).

**To be shown first** in part 4.3b2, on a host with systemd, a journal and a real Docker, before anything was built on it (no experiment under `lab/` has them). Both rows are shown, on the tests' own host (`tests/acceptance/stack_host.py`).

| Rests on | Show | If it does not hold |
|---|---|---|
| **shown in step 2, but for the burst**: the journal is the log of a run's own containers (STK-11, SBX-35) | A container made by the broker with the `journald` driver and the tag `claude-sandbox-run`: once it has ended `workload.log` gives its last 20 lines, also of one that ended at once and of a last line without a newline; its lines are there under `journalctl -t claude-sandbox-run` after it was removed; and they are still there when another container prints 100 000 lines at once, since journald limits how much it takes of Docker as a whole (by default 10 000 messages in 30 s, more on a disk with much room) | It holds without a burst (`tests/acceptance/test_stack_broker.py`), and the burst alone fails: a quiet container kept 7 of its 30 lines, another time 10, while another printed 100 000. So the journal stays, and the README names the limit (`RateLimitBurst`). With Docker as Debian packages it, `docker logs` reads the journal itself, so a burst can also cost the last lines that SBX-35 shows |
| **shown in step 1**: the services' containers can go for the time Sysbox is installed (INST-151) | On a host whose services run, and no run: `install-host.sh --sysbox-version …` installs it and lists the runtime, Docker is restarted, and every service answers a `ping` within 60 s after it; the same where the package does not install, and the services come back all the same. That stopping them is not enough was known: the package's own scripts say so | It holds: `tests/acceptance/test_stack_docker_restart.py` installed the real package (0.7.1) beside the running stack in CI on a GitHub runner (#544, 2026-12-26), on a host with systemd and a Docker Engine in a container of the runner's Docker. Both cases passed, the package that does not install among them |

A Docker without a journal beside it (a test's, in a container) starts no container with the `journald` driver at all: `journald is not enabled on this host`. So the broker takes `local` where there is no `/run/systemd/journal/socket`, for the tests alone: the stack needs systemd.

<a id="part-44"></a>
**Part 4.4 ends it.** What was still the host's after part 4.3b2, and what takes its place:

| After part 4.3b2 | Then | By | Step |
|---|---|---|---|
| a demo's port, published on the web UI's address | the web UI server relays to the demo's address on its outbound network | WEB-23, WEB-330..WEB-332, DEV-59 | 1, built |
| the delegation service's socket for a run, `delegation/run-<run>`, which itself says whose container calls | the service by its name on the agent's own network, called with the container's own token | NET-02, SBX-36, SVC-26, ORC-216 | 2, built |
| the route sets' sockets, `credproxy/runs/<run>/<set>`, in the agent's container and those beside it | tunnels, from the same loopback ports | SVC-87, CPX-07, CPX-08, NET-03 | 3, built |
| gcp-vm's broker, a child of the run's job in the executor's container, and its socket in `sessions/runs/<run>/sockets` | a container of its own, and a port on the agent's network with a secret | SBX-38, SBX-39, SEC-82, SEC-115, VM-58 | 4, built |
| VS Code's socket in `sessions/runs/<run>/pages` | a port on a network of its own with the host, with a secret | SBX-13, SBX-23, SEC-114, WEB-111, WEB-116 | 5, built |
| `host_path` and `ports` in the runtime port and the broker, and the directories the broker mounts them from | nothing: no container of a run has a path or a port of the host | RTM-19, SVC-13, SVC-88, SEC-118 | 6, built |

What the containers find from then on, beside what they have today:

| Container | In `CLAUDE_SANDBOX_SERVICES` | At `/run/claude-sandbox`, a read-only secret | Else |
|---|---|---|---|
| the agent's | `credproxy`; `delegation` where the run orchestrates, by which its tools tell that they are there (ORC-02) | `token`; `plugin-<name>` for each plugin's process that serves it: that one's secret, 64 hex digits (SBX-39). It is reached at `<name>`, the plugin's | `/run/credential-proxy/<set>/routes`, as until now a line `<port> <route> <brief>` for each route, without sockets beside it: `credential_proxy_serve` hands it on with `pass_files` |
| one beside it that takes routes | `credproxy` | `token` | the same file for its own routes, by `sibling_pass("pass_files", …)`. A container that mounts one takes routes: the sandbox service knows it by that (SBX-36, NET-03) |
| a plugin's process | every service | `token`; `secret`, where it serves the agent | the files it names of the run's plan at their places in `/tmp/plan`, laid out as in the executor's container before its program starts; a file of USR-13 is put anew here too |
| VS Code's | none | nothing | its server's secret, in its environment |

- **`run.start_process(name, command, files=[…], serves=port)`**: `command` is a list, its program a path in the plugin's own directory, as `api.server`'s; `files` names variables of the plan's `paths`. It answers the container's name, `claude-sandbox-plugin-<session>-<plugin>-<name>`, of which the plugin may ask
  `workload.inspect` and `workload.log` (SBX-43): so it learns that the process ended, with which status and last lines (LOG-25), and an exit hook can wait for it before it removes what the process still writes (SEC-73).
  - A plugin has one process that serves the agent at a time, since the agent knows it by the plugin's name and one secret. A name whose process still runs is a `conflict`, one whose process has ended is replaced (SBX-56). Once the run has closed the answer is `refused`, whatever there is of the name (SBX-16).
  - The run's agent may call it too: its container is named with the agent's name in the plugin's place, by which its own agent's container then reaches it.
  - A variable in `files` that leads to nothing in the plan adds nothing and fails nothing. A variable whose name the runtime port does not take, a shell's exported function (`BASH_FUNC_…`), is left out of the process's environment.
- **Its end.** The runtime port has no operation that ends a workload gently, and needs none: the sandbox service sends `{"signal": 15}` on a `workload.attach`, and removes the container once it has ended or after 30 s. The exit hooks start after 3 s at most (SBX-14, PLG-41). gcp-vm's then waits for its broker's end, before it removes the entries that one still writes (SEC-73): 27 s more at most, within the 60 s of SBX-05.
  The run's networks stay until the process is gone, also where the job went first (NET-07), and a resumed run's job waits for all of it (SBX-26). Until then the process may ask the sandbox service, which ends the run's connections only afterwards; every other service ends them 1 s after the run closed there (SVC-35).
- **A page server** gets `{"port", "secret"}` as its job's input and prints `{"host", "port"}` once a connection there is accepted: VS Code's asks for its container with `served` and learns the address from `workload.inspect`, and that its program listens from the line that program prints. The service keeps the answer with the run, since the job
  outlives a restart of the service (JOB-08), and what the server prints in `page-logs/<plugin>` of the run's directory, which no container of a run has mounted. VS Code's server cannot look at a header itself, so the plugin's program in that container has the port, checks each request and passes it on to VS Code's server on the container's loopback (WEB-116).
- **A demo** learns from `SANDBOX_DEMO_NAME`, `<RUN_ID>-<port>`, which the dev-server plugin sets in its container, that it is one (WEB-25). The plugin no longer needs to know where the web UI listens: the link is the web UI's to make (WEB-332).

<a id="the-steps-of-part-44"></a>
**The steps of part 4.4.** Six, all built, and stage 4 with them; each a pull request of its own that leaves the sandbox working, cut for small pull requests alone. No step carries anything over for a session of an earlier one: each may assume that none runs.

| Step | What | Requirements | Needs | To update to it |
|---|---|---|---|---|
| 1, built (#548) | **demos through the web UI**: the relay without a sign-in, a port of its own for each demo off loopback, the links; no published port | WEB-23, WEB-25, WEB-122, WEB-249, WEB-330..WEB-332, DEV-50, DEV-59, DEV-60, SEC-75, SEC-112, SEC-113 | | `./install.sh` |
| 2, built (#549) | **the agent's own network and its token**, with the delegation service as their first user | NET-02, NET-06 (the agents' networks), SBX-36 (the agent's container), SVC-08, SVC-26, SVC-27, POLL-24, SEC-08, ORC-02, ORC-56, ORC-59, ORC-61, ORC-62, ORC-64, ORC-66, ORC-77, ORC-99, ORC-159, ORC-190, ORC-216, ORC-295, ORC-296, ORC-302 | | `./install.sh` |
| 3, built (#551) | **tunnels** to the credential proxy, and the networks and tokens of the containers beside the agent's | SVC-15, SVC-81, SVC-87, SVC-12, SVC-31, SVC-35, SVC-39 (removed), NET-03, NET-06 (their networks), SBX-36 (containers beside it), CPX-01, CPX-07, CPX-08, UPX-02, UPX-03, UPX-11, SEC-15, SEC-16, SEC-103 | 2 | `./install.sh` |
| 4, built (#552) | **plugins' processes** in containers of their own, gcp-vm's broker the first | SBX-38, SBX-39, SBX-56, SBX-04, SBX-14, SBX-15, SBX-16, SBX-26, SBX-06 (removed), PLG-54 (removed), USR-13, NET-01, NET-04, NET-07, NET-09, SEC-82, SEC-107, SEC-110, SEC-115..SEC-117, VM-58, VM-76, VM-81, VM-97 (removed), VM-101, VM-117, VM-122 | 2 | `./install.sh` |
| 5, built (#550) | **page servers** at a port with a secret, VS Code's the only one, and its button only once the agent is ready | SBX-13, SBX-23, SEC-114, WEB-111, WEB-114, WEB-116, WEB-142, WEB-334 | | `./install.sh` |
| 6, built (#555) | **no path and no port of the host left**: `host_path`, `ports`, `pass_mount` and `pass_port` go, from the runtime port and the broker too, and the checks that keep them away come | RTM-19, SVC-13, SVC-88, SBX-08, SBX-50 (removed), PLG-21, AGT-77, SEC-111, SEC-118, SEC-120 (removed) | 1 to 5 | `install-host.sh`, for the broker, then `./install.sh`; the template's version goes up, so that it asks for that (STK-09) |

Steps 1 to 5 needed nothing new of the broker: it made the three kinds of network, and containers of the kind `plugin`, already.

**What step 6 found**, and what it did for each of its requirements:

| Requirement | After steps 1 to 5 | Step 6 |
|---|---|---|
| RTM-19 | no container of a run has a path or a port of the host, but the port still takes a mount's `host_path` and a workload's `ports`, and answers `ports`; the broker's `sandbox.create`, `sandbox.inspect` and `sandbox.list` have `ports` too | all of these are gone, and with them the entries `mount:` and `port:` of a run's spec and the empty `ports` that dev-server names for its demo, which would be refused |
| SBX-08, PLG-21, AGT-77 | `pass_mount` is an op, a helper and one `sibling_pass` takes, and refuses every path; `pass_port` is the same and still publishes a port | both are gone |
| SBX-50, SEC-120 (removed) | every path of the host is refused, by its name; no directory of a run on the host is mounted into a container of it | `host_path` is refused as a field that there is not (RTM-03), so the tests that wait for the path's name, `.github/runtime_check.py` among them, wait for the field's, `mounts` |
| SEC-118 | nothing is mounted from `credproxy/runs` and `delegation` any more, but the broker still allows it | the two are off its list; the template's version went from 3 to 4 |
| SVC-88 | host code keeps to it but for `host_path` | the check in `tests/unit/test_architecture.py`, which leaves out the broker and the Docker adapter |
| SVC-13, SEC-111 | the code meets both | tests that look at every kind of container of a run, VS Code's and a plugin's process's among them |

**To be shown first** in part 4.4, each before the step that rests on it is built, on the tests' own host (`tests/acceptance/stack_host.py`) unless the row says otherwise:

| Step | Rests on | Show | If it does not hold |
|---|---|---|---|
| 1 | **shown**: a demo's link on `localhost` opens in the user's browser (WEB-330, WEB-332): `<name>.localhost` has to lead to the loopback without an entry anywhere | Chromium, Firefox and WebKit, as Playwright has them, open `http://<RUN_ID>-<port>.localhost:<port>/` and a WebSocket there. No host of the stack is needed | It holds in all three, the link and the WebSocket (`web/tests/e2e/acceptance/test_demo_links.py`). Safari on macOS is not shown |
| 2 | **shown, one case with the fallback alone**: a container on two networks reaches a service by its name whatever its plugins do to its names and routes (NET-02, SBX-36) | in an agent's container with the vpn plugin's AnyConnect service up (its `dnsmasq` and split routes), with its NetBird service up, and with Sysbox and a Docker daemon of its own inside: `credproxy` leads to the credential proxy and a connection there does its handshake; the internet is reached over the other network. Needs `/dev/net/tun` and Sysbox | It holds with neither plugin, with AnyConnect, with NetBird and with Sysbox and a Docker daemon of its own (`tests/acceptance/test_stack_two_networks.py`). With a NetBird account that has a DNS server for every name it held only with the fallback, which is built: names without a dot go to Docker's resolver, through a resolver the vpn plugin puts in front of NetBird's, and the VPN's routes leave out the networks the container is on (not the runs' whole range, INST-144, which no container is told). NetBird with network routes through another peer is not shown |
| 3 | **shown**: a service on many networks is back on all of them in time (NET-06): the credential proxy is on two or three of each run, not on one | with the networks of 20 runs, 60 in all, the credential proxy's container is made anew: it is on each within 10 s of its start. lab/031 had 0.13 to 0.18 s for one connect after another, in a host within a container | It holds: on CI's runner it was back on 61 networks about 3 s after its start (`tests/acceptance/test_stack_many_networks.py`). On a heavily loaded machine it took about 24 s, where Docker alone was as slow; so NET-06's 10 s stay |
| 4 | **shown**: SIGTERM reaches a plugin's process (SBX-38, VM-81): nobody had attached to a container whose log is the journal before | a container of the kind `plugin`, made by the broker, gets `{"signal": 15}` on a `workload.attach`: its program, behind the init process, ends with a status of its own within 1 s, and `workload.inspect` and `workload.log` give that status and its last lines | It holds: the SIGTERM sent by `workload.attach` reached the process, which ended with its own status in under half a second (`tests/acceptance/test_stack_plugin_processes.py`) |

That 5 s are enough for gcp-vm's broker to send its VM's deletion (VM-81) was a row here, and is none any more: only a person with a real Google project could show it, and nobody can. So nothing rests on it: a plugin's process has 30 s to end (SBX-38), as long as the exit hook has given the broker until now.
One limit for every process, not a time each declares: whoever ends sooner is removed sooner, so only one that hangs costs the 30 s.

That a process of the host reaches a container on an outbound network (steps 1 and 5) needs no row: the runtime port's contract test shows it with a real Docker (RTM-08).

Hosts' tools that a job without a run uses (`claude auth login`, `jq`) stayed on the host with the user's executor, until step 5.6 moved that.

### What stage 4 leaves to stage 5

| What | Becomes, in stage 5 | Step |
|---|---|---|
| the web UI server, the orchestrator driver, run.sh and the sweep on the host, as user units and a timer; lingering | containers of the stack, the web UI's pages and its sign-in in one of their own each; run.sh a thin client; no user unit, no lingering | 5.7 to 5.9, 5.12 |
| the user's executor on the host | a container of the stack with [a few directories of the home](#what-the-users-executor-has-mounted), which the drivers ask too | 5.4 to 5.6 |
| the services' ports on `127.0.0.1` | the sandbox service's alone, for run.sh | 5.12 |
| one user of a machine (STK-18) | stays: the user decided so | |
| the service key in every service, and the user's executor, by which [whoever has the sandbox service](#what-the-sandbox-service-can-reach) has the user's account | the executor has nothing mounted but what its jobs read. No key for each service: the user decided so | 5.6 |
| `host_access` of VS Code's network, and the web UI server's way to a demo over its outbound network | the web UI's container joins the demo's and VS Code's networks. That a VS Code container can reach what the host serves on all its addresses, which the user accepted until then, ends with it | 5.9, 5.12 |
| the web UI's **Update and restart** | dropped: updates are done with `./install.sh` alone, and the General sheet says how (WEB-335) | 5.2 |
| the environment file, the token files, `service.key` in the user's directory | [secrets of the stack](#the-stacks-secrets) | 5.6, 5.11 |
| the stack's state in directories of the user's home, and beside it the mirrors and the projects' data | [a volume of the stack](#the-stacks-volume) | 5.1 |

The wire is language-neutral (JSON values alone, ops described by `hello`), so a service or a client may be
written in another language without changing its callers.

<a id="stage-5"></a>
### Stage 5: the drivers, the user's files and the state in the stack

```mermaid
flowchart LR
  subgraph host["host, as the user"]
    rs["run.sh"]
    br["browser"]
    home[("settings, logins")]
  end
  subgraph root["host, as root"]
    bk["Docker broker, stack.py"]
    sec[("secrets, options")]
  end
  subgraph stack["the stack"]
    ws["web-server, before it sign-in"]
    web["web"]
    orc["orchestrator"]
    sw["sweep"]
    sb["sandbox"]
    svc["the other six services"]
    ex["user-executor"]
    vol[("the stack's volume")]
  end
  rs -- "its token" --> bk
  rs -- "127.0.0.1:17810" --> sb
  br -- "published port" --> ws --> web
  web & orc & sw --> sb & svc
  ex -- "takes jobs: plan, settings, sources, sign-in" --> sb & svc
  home -. "mounted" .-> ex
  vol -. "each its own part" .-> sb & svc
  bk -. "starts, mounts, hands secrets to" .-> stack
```

| Question | Answer |
|---|---|
| How does the browser reach the web UI? | at `http://127.0.0.1:8787`, a published port of [the web server's container](#the-web-uis-container), which passes on to the web driver what is no page; with `./install.sh --bind HOST` at HOST, without a login; with `--sign-in HOST` at the sign-in's port (4180), on every address. Never two of these at once |
| And a demo? | as in stage 4 at `http://<RUN_ID>-<port>.localhost:8787`, behind the sign-in at its subdomain, with `--bind` at one of 32 published ports; the web driver relays each over a network it shares with that demo |
| How does run.sh prove who it is? | the Docker broker answers `stack.token` to a process of NAME's uid, as the kernel says; with that token run.sh does the handshake every caller does. No file of the home has it. With the broker's socket gone, no command of run.sh works, and no container is started either |
| What does run.sh still do itself? | parse its arguments, hold the terminal, and hand over its shell's environment. The run starts with that environment, as ever (INST-92) |
| Where do the web UI's runs get theirs? | from the environment file: what `./install.sh --env NAME` named. Variables of the systemd user session (`environment.d`), which a user unit had, reach nothing any more: a `${VAR}` of a route or a proxy is named with `--env` |
| Why does a driver not ask the user's executor itself? | it listens nowhere and is no service. The sandbox service has it as an executor already, and run.sh reaches that service alone. So `plan` and `settings` are its jobs |

<a id="the-steps-of-stage-5"></a>
**The steps of stage 5**, with their requirements, are in [REQUIREMENTS.md](REQUIREMENTS.md#stage-5-of-the-restructuring-in-fourteen-steps). There too is which of them are one pull request: 5.3, 5.6 and 5.7; 5.8 to 5.10; 5.11 and 5.12. All are built, and nothing of what stood between them for a while is left: no key or token in the home, no port of a service but the sandbox service's, no user unit, no `host_access`. The checks that keep it so are STK-14's, RTM-08's and USR-01's.

<a id="the-update-to-stage-5"></a>
**The update to stage 5** from the default branch's version is one update for the whole restructuring: the [migration script](#migrations), then `sudo ./install-host.sh --user NAME`, then `./install.sh`.

<a id="to-be-shown-first-in-stage-5"></a>
**To be shown first** in stage 5, each before the step that rests on it is built, on the tests' own host (`tests/acceptance/stack_host.py`) unless the row says otherwise:

| Step | Rests on | Show | If it does not hold |
|---|---|---|---|
| 5.1 | the stack's volume outlives what happens to the stack (STK-22), and Docker mounts parts of it that root's program opened | with a file in each of its three directories: `install-host.sh` run again, with a new template, with Sysbox to install and with Docker restarted; Docker killed; the host restarted: the files are there and every service has them. A run's container and one under Sysbox have a volume and a secret from it mounted, write, and see a value put later | the volume is a directory of root's, `/var/lib/claude-sandbox/<uid>/volume`, opened in the same way: the rest stays as it is |
| 5.4 | a terminal session over the sandbox service's port alone (INST-162) | run.sh with no other service's port open to it: starts a run in a terminal, types, changes the window's size, detaches, attaches from another terminal, and goes on after the sandbox service's container was made anew. lab/020 showed attaching with stage 3's service | what is missing becomes an op of the sandbox service; no second port |
| 5.5 | the dashboard is not slower (USR-19) | `GET /api/state` with 30 projects over the worker `settings`: at most 100 ms more than reading the files itself | the sandbox service keeps the last answer until `user-files` tells it of a change, which it does already for a run's files |
| 5.6 | a directory mounted from the home is the same on both sides (USR-20, AGS-13) | in the container: a file replaced by a rename on the host is the new one at once; the lock (`flock`) that a program of the host has on the directory holds in the container, and the other way round; a login refreshed in the container is used by the user's own Claude Code, and one made there is used in the container within 2 s | the lock: the refresh is left to whichever side comes first, and the other reads the file once more before it refreshes |
| 5.6 | claude's sign-in in a container of its own image (AGS-16, SBX-57) | in a container of a claude session's image, as `node`, without a capability, without a terminal and with an empty home: `claude auth login` prints its link, takes the code on its input and leaves `~/.claude/.credentials.json`; written into the user's file that is good for the user's own Claude Code; `claude auth status`, with that one file in the home and nothing else, tells signed in from signed out. Needs a person with an account | the container gets a terminal (`terminal`), and the check whatever else of `~/.claude.json` it turns out to need, made up and never the user's |
| 5.6 | the image for a first sign-in (SBX-58) | on a host without an image of the sandbox's: how long its build takes and how large it is; a session's build after it finds the layers before the plugins' in the cache | it is as slow as a session's first build, which the dialog says too (WEB-339) |
| 5.6 | what becomes of `~/.claude.json` (USR-22) | how Claude Code writes it: the one file mounted, a server added on the host with `claude mcp add --scope user`: whether the container still reads the old file whole, never half of one | where it writes in place and a reader can meet half a file, the user's executor reads it again until it is JSON, five times at most |
| 5.9 | a container of the stack on the networks of many runs, not a service (NET-06, NET-10) | with 20 runs that have a demo and VS Code, 40 networks: the web driver's container made anew is on each within 10 s, answers the web server meanwhile, and relays HTTP and a WebSocket to each. lab/031 had 0.13 to 0.18 s for a connect, lab/036 the relay on one network | NET-06's 10 s become 20 s for the web UI, and the page says that a demo is on its way |
| 5.9 | the web driver listens on one of its networks alone (SEC-127) | as NAME's uid without a capability, bound to the interface of `web`: the web server reaches it; a container on a demo's network, with `net_admin` and a route of its own to the web driver's address on `web`, another container of the stack on `services` and a process of the host get no connection. lab/036 showed the first with one network and a published port, not over 40 networks nor beside a network that the host reaches | the web driver shares no network with a run: a relay container of the sandbox's, one for each `served` container, stands between |
| 5.9 | everything goes through the web server as it came (WEB-341, WEB-331) | from Chromium, through the web server's own image: a session's event stream for 10 minutes, each event within 1 s; a WebSocket of VS Code's and one of a demo by its name on `localhost`; an upload and a download of 1 GB; with `--bind`, at one of the 32 ports, a demo's page and its WebSocket; the web driver's container made anew meanwhile. Shown so far with a stand-in for the driver and short requests alone ([above](#the-web-uis-container)) | what one line of nginx's configuration does not mend: HAProxy as the web server's program for what is passed on, and nginx behind it for the pages, a container more |
| 5.9 | a demo is found by its name (WEB-249, DEV-59) | from the web UI's container on 40 networks: the name with a dot at its end leads to the right container within 50 ms; after that container is gone it leads nowhere, also where the host's resolver answers every name. Shown, but not by the dot: it takes [`ndots:0`](#a-name-that-nobody-has) | the sandbox service answers the address at each request, from `workload.inspect` |
| 5.9 | an address that is not there at a boot (STK-31), and 32 published ports | the web UI at an address of an interface that comes up 2 minutes after Docker: every other container runs, the web server does within 60 s of the address; bringing it up with 32 more ports takes at most 5 s more and Docker's port programs at most 200 MB | fewer ports: as many as the limit allows |
| 5.10 | the same behind the sign-in (WEB-20, WEB-22, WEB-300) | with oauth2-proxy's pinned image, its settings from a file that NAME's uid alone can read, a read-only root and a stand-in for Google: signed in once, the web UI, a WebSocket and a demo at its subdomain work through both programs, the demo and VS Code get no cookie of the sign-in's, and an answer that begins after 190 s arrives. Through `serve-oauth.py`, without a web server between, it works today | the web server passes on to the web driver what the sign-in hands it by one more port that takes demos alone |
| 5.10 | no way past the sign-in (SEC-133) | with `--sign-in`: a process of the host, as another user, and a container on `services` connect to every address of the web server's and the web driver's containers, at every port: none answers | the web server checks a secret that `stack.py` gives it and the sign-in, which oauth2-proxy sends along as a header |
| 5.14 | the whole migration (MIG-09 to MIG-14) | an installation of the default branch's version with sessions running, files that a container wrote as root and as another uid, links that lead nowhere, 5 GB of home copies: after the three commands a session is listed with its conversation and resumes, owners, modes and times are the old ones; the script killed half-way through the copy: the version before runs again after a restart of the machine, the script run again makes it good. And the time it takes for 5 GB | where owners cannot be kept, a file of another uid becomes the user's, which AGS-05 and RTM-11 then have less to do with; where it takes minutes, the script says how far it is |

That a published port reaches a container, that a container starts again after a crash and that the unit brings the stack up without a login needs no row: stage 4 has it. Nor does the broker's knowing its caller's uid (lab/001).

<a id="stage-6"></a>
<a id="what-stage-5-leaves-to-stage-6"></a>
### Stage 6: components on their own, the user's files in the sandbox, images from the registry

Three pull requests, with their requirements in [REQUIREMENTS.md](REQUIREMENTS.md#stage-6-of-the-restructuring-in-three-steps): 6.1 first and alone, then 6.2 and 6.3 beside each other. When all three are in, nothing of the sandbox is tied to the host but
root's layer 1 (Docker, Sysbox, the broker, the compose file, the stack's unit) and `run.sh`. The rest of this document describes the sandbox as stage 5 leaves it; each step of stage 6 brings the parts of it in line that the step changes, and with 6.1 each part lies where [the move](#the-move) puts it.

```mermaid
flowchart LR
  subgraph host["host"]
    arc["the archive: installers, run.sh, broker, compose template, images.json"]
    rs["run.sh"]
    bk["Docker broker, root's program"]
  end
  reg[("registry: services, runs, drivers, web-server")]
  subgraph stack["the stack"]
    drv["image drivers: web, orchestrator, sweep"]
    svc["image services: sandbox (settings), credentials (authentications), agent (logins), 4 more"]
    jobs["image runs: jobs, the stack's executor"]
    vol[("the stack's volume")]
  end
  goo["Google: a workload identity pool that knows the public key"]
  arc -. "digests" .-> bk
  reg -- "pulled by digest" --> bk
  bk -. "starts" .-> stack
  rs -- "token, export, import" --> bk
  rs -- "127.0.0.1:17810" --> svc
  drv --> svc
  jobs -- "takes jobs, asks for settings and authentications" --> svc
  svc --- vol
  jobs -- "signed tokens for tokens, as the runs' executors do" --> goo
```

<a id="each-component-on-its-own"></a>
#### Step 6.1: each component on its own

<a id="the-move"></a>
**The move** (CMP-15, CMP-16), the first of the step's two parts. Its commits move the documents and change nothing else, by a script that goes by `spec/models/move.txt`: for each heading of the two requirements documents, the component of each of its requirements. 1928 requirements under 165 headings: 119 headings go whole, 46 are divided; 477 requirements stay at the root, 1451 go to 38 components.

1. **Requirements.** For each component the script writes `spec/REQUIREMENTS.md` and `spec/SECURITY.md` with one line that says whose they are, and below it each heading that something of the component's stands under, **at the level and in the words it had, with the headings above it**, so that every heading path and every anchor stays. A bullet goes with what belongs to it (the code block, the table, the indented note right after it). What stands under a heading before its first bullet goes with the heading's `*` line. Order stays.
2. **Nothing is reworded** but where a link leads: the target of each relative link is worked out anew from the file it stands in.
3. **Checked** by the same script on the tree before and after: the same IDs, each once; for each the same hash by SPEC-02 as it now reads, which leaves out a link's target; the same text of all that is no requirement, but for headings that now stand in several files; `test_links.py` finds each link and anchor (CMP-06); the model check passes on every folder. A requirement added after the list was made is not in it, and the script stops and names it.
4. **After the move**, in commits of their own: the README's parts, the tests, CI, the roles; and [the clearing](#nobody-names-another), with the check of names.

By which rule the list was made, for what comes later:

| A requirement | Goes to |
|---|---|
| of one component | that component |
| of the web UI | `web`, which is built on the web driver, but `drivers/web` where its sentence says what "the web UI server shall" do. So the open point is settled by the sentence's actor |
| of the orchestrator | the plugin; `drivers/orchestrator` where "the orchestrator driver shall"; the delegation service what stands under its heading |
| of a service and its callers | whoever the sentence says shall do it; what every service does: `src/services/interface` |
| of a rule over the code that `test_architecture.py` checks, of the stack, the installers, logging, CI, the example roles, the security model | the root: it holds for several |

<a id="the-move-table"></a>
| Section of REQUIREMENTS.md | To | But |
|---|---|---|
| the document's beginning; Installation and running, its Host prerequisites, install-host.sh, install.sh, The migration script, Drivers, Systemd units, The host services' environment, Docker's build cache | root: installers and stack serve all | INST-76: `drivers/cli` |
| › Sessions | `drivers/cli` | INST-02, INST-05, INST-141, INST-142, INST-147, INST-148: sandbox service; INST-04: `web` |
| › Image build | sandbox service | INST-38, INST-47, INST-131: `project-setup` |
| Configuration › Project file | `src/interfaces/driver` | CFG-16: `git-workspace`; CFG-29: sandbox service; CFG-30..CFG-33: root (run.sh, the broker and two services) |
| › Plugin access to configuration | `src/interfaces/plugin` | |
| Authentications › The authentication file | credentials service | what the page shows and takes: `web`; AUTH-08, AUTH-26, AUTH-27: `src/interfaces/driver` |
| › Authentication types, › Authentication settings | `src/interfaces/driver` | |
| Settings, but Mounts and ownership (`src/orchestration`) | `src/interfaces/driver` | what is one agent's: that agent; SET-70: `src/interfaces/agent`; SET-16, SET-20..SET-22, SET-38, SET-39: `git-workspace`; SET-19, SET-65: `token-auth`; SET-32, SET-34, SET-40: `drivers/web`; SET-33: `src/interfaces/plugin` |
| Web UI, all but the next two | `web` | "the web UI server shall": `drivers/web` |
| › Google sign-in | root: the stack's | |
| › VS Code | `vs-code` | |
| Agents, › The agent interface; › claude, › copilot, › deepseek | `src/interfaces/agent`; the agent named | AGT-03: root, a list of all |
| Workspace mirror | sandbox service | MIR-07, MIR-09, MIR-12, MIR-13: `drivers/web` |
| Services: its beginning, the stage 6 table, The services' containers, Files belong to their service | root | STK-08, STK-18: `src/broker` |
| › Service daemons, › The service interface's wire, › Callers | `src/services/interface` | |
| › Runs | `src/services/interface` | the kept runs and what a run's process does (SVC-53..SVC-60, SVC-62, SVC-65, SVC-66, SVC-69, SVC-70, SVC-76, SVC-78): `src/interfaces/driver`; SVC-61: `drivers/cli` |
| › Jobs | `src/interfaces/driver` | SVC-41, SVC-45, SVC-46, JOB-06, JOB-07, JOB-10: `src/services/interface`; JOB-02, JOB-12, JOB-14: sandbox service |
| › The client half | `src/interfaces/service` | SVC-68, SVC-82..SVC-84, SVC-88: root |
| › A run's plan and what the user has entered | `src/interfaces/driver` | USR-01, USR-25: root; USR-13: sandbox service; USR-23: agent service |
| › The runs' networks | sandbox service | NET-05, NET-09..NET-11: root |
| › the six services with a heading of their own; Polling service | each its service | |
| Runtime port, Storage port | `src/orchestration` | RTM-06, STO-14: root; STO-12: `src/storage` |
| Plugins › Enabling plugins, › The plugin interface with its three | `src/interfaces/plugin` | PLG-05: root, a list; PLG-32: `drivers/web` |
| Plugins › each plugin | that plugin | orchestrator › Delegation service: that service; › Example roles: root (`examples/`) |
| Logging; The requirements' formal model; Components; Tests in CI | root | LOG-07: `web`; LOG-23: `gcp-vm` |

| Section of SECURITY.md | To | But |
|---|---|---|
| Security model; the installers' four; The authentication file (the export, what is documented); Google sign-in; Logging; Tests in CI | root | SEC-140, SEC-141 (the signing key): credentials service |
| Authentication types | credentials service | AUTH-13: `web` |
| Settings › Sandbox and agent settings; Agents; Plugins | the agent or plugin named | orchestrator: ORC-111, ORC-283: `drivers/orchestrator`; ORC-190..ORC-192, ORC-302, SEC-59: delegation service |
| Web UI › Installation and launch, › Development server; › Network exposure, › Roles, › Demo servers; › VS Code | `web`; `drivers/web`; `vs-code` | SEC-127, SEC-130, SEC-133: root |
| Services › Service daemons, › wire, › Callers | `src/services/interface` | SEC-96, SEC-99, SEC-101, SEC-103, SEC-104, SEC-124, SEC-125: root; SEC-98, SEC-100: `src/interfaces/service`; SEC-116, SEC-117: sandbox service |
| › Jobs | `src/interfaces/driver` | SEC-81, SEC-126: root |
| › The services' containers; › The runs' networks | `src/broker`; root | SEC-110, SEC-111, SEC-128: root; SEC-107: sandbox service |
| › each service; Polling service; Runtime port; Storage port | that service; `src/broker`; `src/storage` | SEC-82: `gcp-vm`; SEC-92, SEC-95: `src/orchestration` |

| Section of ARCHITECTURE.md | To |
|---|---|
| Rules; Layers, Where new code goes, Host processes; The stack with its volume, options and secrets; The host image and The web server's image (one part each from 6.3 on); The runs' networks; The web UI's containers; Stage 6; Migrations; How a run boots | root: they say how the parts stand together |
| Whose a container is; What the sandbox service can reach; Docker's own restart; The Docker broker | `src/broker` |
| Jobs and their executors, The worker `settings`, The driver interface, Settings with Declaring settings; from The sandbox service: A run's plan, A run without a session | `src/interfaces/driver` |
| The sandbox service, the rest; An agent's sign-in | sandbox service |
| The delegation service and the orchestrator driver | delegation service |
| The service interface | `src/services/interface` |
| The agent interface; `agent.py`; `userFiles` (gone with 6.2) | `src/interfaces/agent` |
| The plugin interface, `plugin.py`, The token interface, The provider interface, The project's view | `src/interfaces/plugin` |
| The credential proxy; The polling service; The web driver | each its component |
| The runtime port; The storage port; What each service keeps; What stays out of the port | `src/orchestration` |
| Feature mechanics: each row | the component it names; Image build, Docker build cache, uid: root |
| What crossed into a container before stage 4; What stage 4 leaves to stage 5; Stage 5; and in REQUIREMENTS.md the tables of the five parts, of stage 4 and of stage 5 | nowhere: they go, being built, and the history has them |

FORMAL_MODEL.md stays at the root whole, as the model check's description; its list of the models goes, since the check prints it. `spec/check.py` and its tests stay.

| Model | To | How |
|---|---|---|
| `dev-server`, `gcp-vm`, `upstream-proxy`; `chat-bridge` | their plugin; `agents/claude` | whole |
| `web-sessions`, `web-settings` | `web` | whole; each names the few sections of `drivers/web` too, on which it is built |
| `small-plugins` | `ca-certs`, `vpn`, `agent-status`, `data-mounts`, `virtualization` | divided |
| `workspace` | `git-workspace`, `vs-code`, `project-setup` | divided |
| `agents` | `src/interfaces/agent`, `agents/claude`, `agents/copilot`, `agents/deepseek` | divided; an agent's part has one constraint more, `(assert (= agent …))` |
| `tokens` | `token-auth`, with the token interface's clauses; `github` | divided |
| `polling` | the mirror's part to the sandbox service and `drivers/web`; the rest stays at the root | divided |
| `installer`, `ci`, `security-model`, `example-roles` | root | whole: their sections are the root's |
| `sessions`, `image`, `configuration`, `agent-settings`, `authentications`, `orchestrator`, `web-access`, and `polling`'s rest | root | whole: each asks whether requirements of several components contradict each other, which no part of it could |

- **Divided** means: a clause, a mark or a waiver goes where its requirement goes, unchanged; with it go the declarations it uses, those that these use, and every constraint that speaks of a variable among them, copied where two parts need one. This was tried on the solver: every part above passes, with the same clauses in all as before. The parts of `orchestrator`, `web-access` and of the polling service apart from the plugin interface do not: outcomes of theirs are decided by clauses of both.
- **Each entry of the exempt list** goes with its heading; one whose heading is divided goes with each part.
- **How the checks find their files afterwards**: by the tree, never by a list. The model check takes every folder `spec/` that Git tracks, or one component's; the trace check (CI-23) reads the requirements documents of each; the Mermaid check the models' READMEs of each; `test_architecture.py` has the component of a file from its path and its rules where they are, which CI reads too (CI-53).

| Part of README.md | To |
|---|---|
| what the project is; Quick start; what the host needs and what `install.sh` does; the volume; who can connect to what; The auto-merge's settings on GitHub; Release notes | root, without what is said of a plugin, an agent or a driver: it links to the three folders they lie in |
| the settings of a group, a role and a project in the Quick start's comments | `src/interfaces/driver` |
| run.sh's commands | `drivers/cli` |
| where the logs are of each service; what a run's containers are | the service or the root's part on the stack |
| `/data` and who can put a file there | `data-mounts` |

**Tests** go with what they test: `src/services/tests` and `src/interfaces/tests` are divided by the component whose requirement a test names, and what tests of several share lies in `tests/support/`. The tests that need the real plugins, agents and drivers together go to `tests/real/`.

<a id="nobody-names-another"></a>
**Nobody names another** (CMP-07 to CMP-10). A deterministic check in place of the two there were (PLG-63, and the one on drivers in `test_architecture.py`), which both left out comments, tests, agents, documents and CI.
It has no list of what is still to do: when the step is merged, nothing passes but the exceptions of CMP-10.

**The clearing** (CMP-15, CMP-17 to CMP-19), the second part. How much there is: some 120 files of code, most in a comment alone; some 335 of tests, nearly half of which take `claude` where a stand-in agent would do (both counted before stage 5 was through); and by `move.txt` some 220 requirements, a quarter of them the root's and half of them
only because they cite the ID of a requirement that will be another component's.

| How a requirement names another | Today, say | Cleared |
|---|---|---|
| it cites another's requirement | CI-26 cites GH-14 | what it needs of that is said, or the ID goes; whoever is built on the other may cite it, so the reference turns round |
| in an example in brackets | LOG-05, LOG-15, LOG-25 | "a plugin's process", "a plugin's log": the example goes to that plugin's document, where it is one |
| in a list of all | AGT-03, PLG-05, the table of AUTH-16 | the rule by the manifest at the root ("each directory under `agents/`", "a plugin whose manifest says that its settings enable it"); each row a requirement of its component |
| as the one that has a feature | SET-57, SET-77: claude and deepseek take a model, WEB-213 lists who shows it | "an agent whose manifest lists models"; that claude's does is claude's |
| it is wholly about one | SEC-18 to SEC-20 and DM-04, SEC-04, INST-29 | goes there with its ID |
| the stack and its drivers | STK-30, INST-90, SEC-124: "the web UI server, the orchestrator driver, the sweep" | "each container that a driver's manifest declares" (CMP-14) |

- **What a reviewer reads.** Of the move nothing but that its check passed (CMP-16). Of the clearing, the list that its check prints (CMP-18): each requirement before and after, with what is gone of its names, numbers and quoted texts, so that a limit that was lost shows without a comparison by eye; and beside it the tests that hold it, which are the ones that held it before.
- **Tests** take a stand-in plugin, agent or driver out of `tests/stubs/`, whose manifest declares what the test is about. A test that needs the real one is that component's own, or lies in `tests/real/`. Names stay, so that the check can find them.
- **The root's models are an exception**, and one that cannot be avoided: `configuration` or `web-access` asks whether requirements of several components contradict each other, and names them by their IDs. Nothing but headings and IDs is let through there.
- **No exception** for the root's README and the list of licences: the README links to `plugins/`, `agents/` and `drivers/`, where GitHub lists the folders and each has its own README, and the list of licences names packages, no component.
- **The web server's recipe and configuration** go to `drivers/web`, whose container it is: its manifest names the recipe, and the lower layer builds what a manifest names. A name that is an ordinary word too (`github`, `web`) says so in its manifest, so the check has no list.
- **The compose file's drivers** come from their manifests (CMP-14): `driver.json` gets `containers`. Root renders the file from the host's part it runs from, as it reads the manifests' flags today, gives each container that passes requests on by a container's name its `ndots:0` ([why](#a-name-that-nobody-has)), and what may stand in the result is checked as ever (STK-14).

**Which tests run when** (CI-03, CI-05, CI-52 to CI-55):

| Event | Runs |
|---|---|
| a push | the unit tests of the changed components; the acceptance folders that changed; the checks of the architecture |
| a pull request that is a draft | nothing more |
| ready: a plugin, an agent, `web` or `drivers/cli` alone | its own unit, integration and acceptance tests |
| ready: `drivers/web`; `drivers/orchestrator` | its own and `web`'s; its own and the orchestrator plugin's |
| ready: a service, behind its shared part | that service's own |
| ready: a lower layer, an interface, `src/common`, a service's shared part | its own, those of all that is built on it, and the tests across components with the real plugins and agents |
| ready: a file of the root's that is no document | the tests across components |

So what two plugins break between them, or a plugin and the image, is found with the next change of the core or the root: the user decided so, for the time it saves. The auto-merge rests on a component's own tests (CI-26).

**`web` merges by itself too**, and what lies in the `spec/` of a component that does is no exception: the user decided that CI merges it on approval. So a plugin's or the pages' security requirements can change with no person having looked, but for the reviewer app, whose briefing names it (ORC-304). SECURITY.md says so.

#### Step 6.2: what the user has entered is the sandbox's

| What | Kept by | Its shape in the storage port | Answered to |
|---|---|---|---|
| this machine's settings, roles, project groups, projects | sandbox service | `settings` (`system`, `roles`, `group/<name>`, `project/<name>`): records | a driver; the stack's executor |
| the authentications; their files | credentials service | `authentications` (one record), `authentication-files` (entry, field): blobs | the stack's executor; a driver, with no secret (SEC-126) |
| the signing key, the issuer, the provider registered with Google | credentials service | `signing` (one record): the keys, one or two, each with its number and when it was made | nobody (SEC-140); a driver, the public halves |
| an agent's login | agent service | `logins` (agent): a blob | the agent's own code, in a job |

- **Only who reads changes.** The jobs `plan`, `settings` and `catalog` of the driver interface have the reading, the checks and the saving in one place each. They ask the two services in place of the file system: the service that is asked hands `settings` what it has and keeps what comes back; `plan` and `catalog` ask as `executor`. No service asks another. A run's plan holds what it held (USR-03), so plugins and agents see no difference.
- **What goes**: the container `user-executor` with its mounts and the option `mounts`; the jobs `user-tree`, `user-login` and `paths`; `hostFiles`, `userFiles`; `--mount`, `--project` and `--group` of install.sh; `SANDBOX_SETTINGS_DIR` and `PROJECT_CONFIG_FILE` as the user's variables. The worker `user-files` becomes `watch`: it follows both services' streams of changes, a token signed anew among them, and tells the service that asked.
- **Seven security requirements go with what they protected**: SEC-13, SEC-24, SET-07 and SET-11 (the copy of the agent's home), AGT-41 (the tokens left out of the copy of Copilot's), SEC-47 and AUTH-05 (the mode of the authentication file in the home). What the services keep in its place, SEC-93 keeps for the user alone.
- **An executor stays, and is not the user's**: `jobs`, the stack's executor. The polling sources, actions and status commands, the agents' suggestions, models, sign-ins and forget hooks are plugin and agent code that runs without a run, which no service and no driver may run (SEC-81). It has nothing mounted but its token, the environment file and the certificates. Its identity, `executor`, stays.
- **The sign-in** is [the one of step 5.6](#an-agents-sign-in), its last step another: the job hands the login to the agent service. Copilot gets one too (AGT-93): its program shows a code instead of taking one, which the manifest says (`signInCode`).
- **The lock of a refreshed login** is the agent service's, between the providers of several runs; the file lock with the user's own program goes, since the two have a login each.

<a id="google"></a>
**Google: the sandbox is its own identity provider** (AUTH-37 to AUTH-46, USR-12 to USR-14, SEC-140 to SEC-142; [the research](../research/google-auth/index.md)). The user registers the sandbox's public key with Google once, and from then on nothing of the host is needed, nothing runs out and nobody signs in. No container renews anything, and there is no Google sign-in.

```mermaid
flowchart LR
  user["the user, once"] -- "issuer, key set, a role for each entry's subject" --> pool["Google: the pool and its provider"]
  subgraph stack["the stack"]
    cred["credentials service: the signing key"]
    exe["the stack's executor: plans, checks"]
    prox["credential proxy"]
  end
  subgraph run["a run's host side"]
    job["the run's executor: mints"]
    proc["a plugin's process"]
  end
  cred -- "a token of 1 h for one entry" --> exe
  exe -- "with the entry" --> prox
  exe -- "in the plan, for the entries the run mints with" --> job --> proc
  job & proc & prox -- "signed token, then the service account's" --> pool
```

- **An entry on the sandbox's own identity** is one without an uploaded `credentialFile`, once a provider is registered. Whoever asks for it gets as its `credentialFile` what Google's library takes: `{"type": "external_account", "audience": "//iam.googleapis.com/<provider>", "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "token_url": "https://sts.googleapis.com/v1/token", "credential_source": {"file": <the token's place>}}`. In a plan
  the token lies beside it and is put anew as a further file is today (`follow`, `secret.put`: [as built](#federated-google-credentials)); the credential proxy writes both to its `/tmp` for one mint.
- **The token**: `iss` the issuer, `sub` the entry's name, `aud` `https://iam.googleapis.com/<provider>`, which Google expects where the provider names no audience, `iat` 60 s back, since Google takes none from the future, `exp` 1 h on, the key's number in the header. The credentials service signs with PyJWT, which `uv.lock` has, and keeps a token in its memory alone.
- **One subject for each entry**, bound at Google to that entry's service account. With one for all, a run set up for one account could act as every one that is registered. The name is the subject because the user reads it at Google; so an entry that is renamed, or whose name is used again for something else, wants a look at what is granted there (AUTH-42).
- **What changes for who mints is the loading alone**: token-auth's `mint.py`, gcp-vm's `google_token` and the proxy's `_gcp_token` each load the file that `credentialFile` names with `google.auth.load_credentials_from_file`, whatever its type, and have it act as the entry's service account, unless it is that account (`service_account_email`): Google lets none act as itself. `google.auth.default` goes from all three,
  and with it the search in gcloud's directory, in the environment and at the metadata address (USR-14). A mint without a run (a project's view) has the same from the stack's executor, and says why it failed as any provider does (PLG-36).
- **An entry names its service account** (AUTH-16). A route could name an entry without one and act as whoever had signed in on the host. There is nobody signed in any more, and the pool's own identity some of Google's services do not take. So `serviceAccount` is required by the type: such a route's run stops at its start, naming the entry and the field (UPX-08), the view of a project says so, and the migration names each (MIG-19).
- **An uploaded file** works in any case, also where an organisation takes no provider: a service account's key, best one for each account. A login file (`authorized_user`) is taken too, since it needs no host; it can do all that its user may in Google Cloud, and may end when its organisation ends such sign-ins, after 16 h by default. What rests on the host is refused as it is uploaded, not when a run starts (AUTH-43).
- **The check** (AUTH-44) is a job `google-check ENTRY` of the stack's executor, core code of the driver interface, which the credentials service has run for a driver. It does the two requests one after the other and passes on what Google says:

  | It ends at | Google says, as a rule | To set right |
  |---|---|---|
  | the exchange | that the provider or the pool is not there | the provider's name in General, its project's number |
  | | that the token's issuer or audience is not the provider's, or its signature or key is not known | the issuer or the key set at the provider: registered again with the commands shown |
  | | that the token is of the future or has ended | the machine's clock |
  | the service account's token | that a permission (`iam.serviceAccounts.getAccessToken`) is denied | the command beside the entry; it may take some minutes to work |
  | | that an API is not switched on | the first of the commands, in the project that Google names |
  | nothing answers | | the proxy variables (`--env`), the certificates |

  The web UI shows Google's words, and this only beside them.
- **The commands** (AUTH-41, AUTH-42) follow Google's advice: a project of its own for the pool, one provider in a pool, the project's number and never its ID in a name.

  ```sh
  gcloud services enable iam.googleapis.com cloudresourcemanager.googleapis.com iamcredentials.googleapis.com sts.googleapis.com --project PROJECT
  gcloud iam workload-identity-pools create claude-sandbox --location global --project PROJECT
  gcloud iam workload-identity-pools providers create-oidc sandbox --location global --project PROJECT \
    --workload-identity-pool claude-sandbox --issuer-uri ISSUER --attribute-mapping google.subject=assertion.sub --jwk-json-path keys.json
  gcloud iam workload-identity-pools providers describe sandbox --location global --project PROJECT --workload-identity-pool claude-sandbox --format 'value(name)'
  gcloud iam service-accounts add-iam-policy-binding ACCOUNT --role roles/iam.workloadIdentityUser --member principal://iam.googleapis.com/projects/NUMBER/…/subject/ENTRY
  gcloud iam workload-identity-pools providers update-oidc sandbox --location global --project PROJECT --workload-identity-pool claude-sandbox --jwk-json-path keys.json
  ```

- **Another key** (AUTH-45, AUTH-46). A key set at Google is replaced whole and cannot be got back, so a change without a break takes two uploads: both keys, then the new one alone. In between the sandbox goes over, once Google has shown that it takes the new one. The sandbox never has more than two of the 8 keys that a set may hold.

  ```mermaid
  stateDiagram-v2
    [*] --> One : the first key, made by itself (AUTH-37)
    One --> Two : a new key asked for, the first still signs (AUTH-45)
    Two --> Two : the check with the second refused by Google (AUTH-46)
    Two --> One : the check passed, the second signs, the first is gone (AUTH-46)
  ```

  Where somebody may have read the old key, the user uploads the new half alone at once: the old key is worth nothing from then on, and until the sandbox has gone over, some moments later, no run can mint.
- **Who has read the volume** (SEC-142) has what a service account's key would give, for every account that is registered, from anywhere, until the key set is replaced. That is the price of needing nothing of the host; the sandbox service, were it taken over, could have tokens signed for an hour at a time and not get the key. The export leaves the key out (CFG-31), so another machine is registered by itself, with a pool of its own.

<a id="to-be-tried-with-google"></a>
**To be tried by a person once it is built.** The user decided to build this without a trial on a real Google project, so ASM-40 and ASM-41 ([assumptions](../research/assumptions.md)) stay open: the acceptance tests have a stand-in for Google that checks the signature, the issuer, the audience, the times and the subject, and cannot show that Google does the same. It takes a Google project whose owner one is, and two service accounts:

| | Do | It holds where |
|---|---|---|
| 1 | register with the commands that General shows, copied as they are | none is refused; the issuer that nothing serves is accepted |
| 2 | save the provider's name; for entries A and B, each with its own service account, run the command beside it; start the check of each | both say that Google gave a token |
| 3 | in a run with A: `gcloud auth print-access-token` and a call with it; a route without and one with an `accessBoundary`; `vm up` | all of them work (the three uses of ASM-40) |
| 4 | give A the service account of B, without the command, and start the check | it ends at the service account's token, with Google's own words: one entry's token is worth nothing for another's account |
| 5 | leave the run of 3 for 75 minutes, then do 3 once more in it | all of them work (ASM-41) |
| 6 | a new key: upload both, go over, upload the new one alone, all while that run is open | the run mints after each step, and the check passes at the end |
| 7 | an entry with an uploaded service account's key | the check and a run pass, also with nothing registered |

If 1 or 2 fails for a reason that no command puts right, or the organisation refuses the provider, the upload of 7 is the way that stays, and the sandbox needs no change for it.

**Export and import** (CFG-30 to CFG-33, SEC-136 to SEC-138). Two operations on the stack's own socket, which NAME alone opens and no container has. `run.sh` asks for both by the program that it starts for its token (rule 10). For `stack.export` root's program runs, in the sandbox service's container and in the credentials service's, a command of that service's that reads its own collections, and hands what both print to run.sh; neither service has an op for it, so whoever holds the driver's token, or the executor's, cannot ask. `stack.import` goes the other way by the sweep's container, which is a driver: it saves as the web UI does, checks included, once all of it has been checked. So a secret crosses no network on the way out, and root's program reads none of it as a path or a command.

**The migration's part** (MIG-17 to MIG-19): the script writes the collections above into the volume itself, as it does the sessions.

#### Step 6.3: images and logs

<a id="one-image-for-each-trust-boundary"></a>
**One image for each trust boundary** (STK-38). The web server's image and oauth2-proxy's stay as they are.

| Image | Holds | Boundary |
|---|---|---|
| `claude-sandbox-services` | `src/services`, the runtime and the storage port with their backends' client side, `src/common`; as data: the `Dockerfile`, `agents/`, `plugins/`, the container sides, from which it builds the agents' images | holds the service key; runs no plugin or agent code (SEC-81) |
| `claude-sandbox-runs` | the driver interface with its jobs, the plugin and the agent interface, `plugins/`, `agents/`, the service client, a session's holder, `src/common`; every `hostPackages` | the plugins' and agents' code |
| `claude-sandbox-drivers` | `drivers/orchestrator`, `drivers/web`, the part of the driver interface that drivers import (rule 13), the service client, `src/common`; the manifests | holds the driver's token; runs no plugin or agent code |

- **The sweep belongs to the drivers.** It is a client of the services with the driver's token and calls the driver interface alone, so no plugin code may lie beside it. The hooks that it causes run in `jobs`.
- **"Only its own"** (STK-38, STK-41) is the closure of what an image's commands import, worked out from the code by the layers, not a directory each. So shared code is in each image that uses it, copied, never mounted: `src/common`, the wire and the service client in all three, the driver interface in two. The Python packages are divided in the same way, a group of `uv.lock` for each.
- **A holder's program** lies with the sandbox service today and moves to the driver interface's side, since it runs in the runs' image.
- **One recipe, three targets**, so that the layers with Debian's and Python's packages are shared where they are the same.
- **Nobody's user** (STK-40). In the images the user is `sandbox`, 1000. Compose and the broker start each container with NAME's uid, and mount over `/etc/passwd` a file of root's with that uid as `sandbox`, since `ssh` starts for no uid without an entry; `/home/sandbox` is open to every uid to pass through, and what lies in it is mounted and NAME's own. No path in a container has the user's name any more, so none can be the user's.
- **The host's certificates** go to root's program with `stack.up` and from there into each container, in place of the bundle that the image had; an image without a host's certificates is one for everybody. An image that install.sh builds from a clone has none either: they lie in the build's context, each step that fetches something has them mounted for itself alone, as the page build has since stage 5, and they are left out of the digest of the inputs (STK-39).

**From the registry** (STK-05, STK-39, CI-32 to CI-51). install.sh hands over digests; root's program knows the registry and the names from its own template, and pulls. So NAME can have the stack run any image that was ever pushed under these names and, as today, one built on the machine from a clone (the broker builds for NAME), and no image of another registry.

| | |
|---|---|
| **The archive** | `claude-sandbox.tar.gz` on the GitHub release `main`: the host's part, and `images.json` with the digest of each image. It names which images go together, also where they were built for different commits; the commit without an image of its own needs no rule |
| **Install and update** | download, unpack, `sudo ./install-host.sh --user NAME`, `./install.sh`; the second only where the template changed (STK-09) |
| **Debian's security updates** | the weekly build, which takes every package's newest version; the machine has them with its next `./install.sh`, for which the General sheet shows the commands (WEB-335) |
| **An ARM machine** | builds from a clone, as whoever develops the sandbox does: CI pushes `linux/amd64` alone |
| **The packages on GitHub** | the owner makes the four public by hand, once; CI-50 fails until they are |
| **What is still built on the machine** | a session's image and what a plugin builds (VS Code's holds Microsoft's server, which is not ours to pass on) |

**Logs.** The runs' containers log into Docker's own log files (the driver `local`, two files of 10 MiB), which `workload.log` reads, in place of the journal, which drops lines in a burst. Since a removed container's log goes with it, the sandbox service keeps the end of it with the session (SBX-60), and `run.sh --log` shows it (INST-163). The stack's own containers go on in the journal.

#### To be shown first in stage 6

| Step | Rests on | Show | If it does not hold |
|---|---|---|---|
| 6.2 | Copilot's sign-in in a container (AGT-93) | in a container of a copilot session's image, without a terminal and with an empty home but for a `config.json` that asks for plain text: `copilot login` prints its address and code within 30 s, ends with status 0 once the code was typed in, and leaves a token in `config.json` that the credential proxy can send. Needs a person with an account | the container gets a terminal; where the token is in no file, Copilot stays with `copilot-token` alone, and the user is asked |
| 6.2 | the token's life (AGS-08) | whether Copilot's token of `copilot login` lapses, and what refreshes it | the provider refreshes it as Claude's |
| 6.2 | the dashboard is not slower than in stage 5 | `GET /api/state` with 30 projects: no slower than with step 5.5's worker | the sandbox service answers what needs no check without the job |
| 6.3 | an `/etc/passwd` mounted for a uid the image does not know (STK-40) | as uid 1234, read-only root, no capability: `ssh`, `git`, `openconnect --version` and Python's `Path.home()` in each image | an entry for every uid from 1000 to 65535 in the image |
| 6.3 | what each image needs (STK-41) | the closure worked out from the code, each image started with it alone: every service answers, a run with every plugin starts, each driver is ready | a module imported by its name as a text is declared where it is imported |
| 6.3 | the weekly build finds newer packages | an image built on a base of two months ago against one built today: `openssl`'s version differs | the base image's digest is raised by the weekly run too |

<a id="open-for-stage-6"></a>
**Open**: whether Google takes the sandbox as a provider, which [a person tries](#to-be-tried-with-google) once it is built. **Not planned**: a sign-in to Google, or anything that renews a credential of the host's; a database in place of the file backend, which may come later through the storage port.

What each service keeps, and where it lies, is in [What each service keeps](#what-each-service-keeps); its working
files are in [What stays out of the port](#what-stays-out-of-the-port).

<a id="migrations"></a>
## Migrations

**The rule.** The product holds no migration code: install.sh, install-host.sh, the stack, the services and the drivers know a fresh installation and an update from one version of the stack to the next. Where a change needs more (a unit to remove, a session to end, a file to move or to write anew in another form), then:

- One script at the repository's root does all of it, and nothing else does any. Its head names the version it migrates from and the one it migrates to. The user runs it by hand, once; running it twice does no harm; it says what it did and what it left, and until it is through the version before still works.
- The product's part is a refusal that names the script, before anything changes, where an installation was not migrated. It tells by one thing, which the script removes last.
- The script has a section of requirements of its own (area `MIG`), and tests in files of their own. Once the user says that the migration is done, one change deletes all of it, the refusals too. An ID of it is never used again.

### The migration to the stack

`migrate-to-stack.py`, from the default branch's version of before this restructuring to the stack of stage 5 (MIG-01 to MIG-16, SEC-134, SEC-135). This part goes with it.

```mermaid
flowchart TD
  check["checks: root, whose broker, the volume, free space (MIG-05 to MIG-07)"] --> say["one line says what ends (MIG-08)"]
  say --> drv["the drivers' and the sweep's units stopped"]
  drv --> ses["the old sandbox service stops each session, exit hooks run, 120 s at most (MIG-09)"]
  ses --> left["what is left of the runs' containers removed, the services' units stopped, the processes they had started beside them ended: the sessions' holders, the jobs' (MIG-10)"]
  left --> copy["the volume made, the copy (MIG-11)"]
  copy -->|"fails, or a signal"| back["the units started again, everything of before as it was (MIG-12)"]
  copy --> gone["units, old broker, launcher, environment file, service key and the two tokens removed; the sandbox service's unit last (MIG-13)"]
  gone --> rest["what it did, what it left, what comes next (MIG-15)"]
  rest --> next["install-host.sh, then install.sh: a fresh installation that finds the volume filled"]
```

| In NAME's home | In [the stack's volume](#the-stacks-volume) |
|---|---|
| of `~/.local/state/claude-sandbox`: `sessions/` but for `runs/` and the socket in it, `runs/`, `agent/homes/` and `agent/runs/`, `plugin-data/` | the same places below `state/` |
| `~/.local/share/claude-sandbox/data/` | `data/data/` |
| **not**: the open runs' working files, sockets, credentials and keys, `credentials/`, `credproxy/`, `delegation/`, `poll/` | the sessions have ended, and the stack makes its own |
| **not**: `~/.agent-workspaces` | what lies there is of runs whose end was missed; the next run would remove it (MIR-11). In the home it stays for whoever wants something out of it |
| **not**: `~/.local/share/claude-sandbox/vscode/` | VS Code's extensions and settings of the runs that are kept, which lie otherwise in the stack: such a run starts VS Code afresh |

- **How the old service is asked.** It listens on `sessions/daemon.sock` and speaks version 1 of the wire: one line of JSON for each request, the driver's without a token: `{"v":1,"op":"hello","args":{}}`, then `list` or `stop` with `{"id"}`. That no run is open or ending any more is seen by its records, `sessions/runs/<run>/run.json`: the last one goes once the run's job has ended.
- **Before install-host.sh, not after**: the old broker's restart alone ends every session within some 8 s, whoever does it. So install-host.sh refuses while that broker is there (MIG-02).
- **How each tells.** install-host.sh by root's copy of the broker: a `broker.py` with neither a `stack.py` nor `.unfinished` beside it, the mark of a run of this version's install-host.sh that was cut short; it opens nothing of the home (INST-16). install.sh by the user unit `claude-sandbox-sandbox.service`, which no version of the stack has.
- **A copy cut short.** The script makes a mark in the volume before it copies (`.migrating`, which nothing of the product reads), and removes it last. With the mark and the unit there, the next run empties the volume and copies anew, since the old version may have run in between. Without the mark, what is in the volume is somebody's, and the script stops (MIG-06).
- **The copy as root** (SEC-134) opens every directory by its descriptor and follows no link (`os.fwalk` with `dir_fd` does). It needs no container and no image. A directory to copy that is itself a link, and a project's data directory that is one, stop the script before anything ends, since the copy would leave out what they lead to; the link is named.
- **Another form.** What a session's or a run's record of the version before says otherwise than the stack writes it (that prompts wait, say, in a session that has ended), the script puts right in the copy, so that no service has to know of it (MIG-01).
- **How long nothing runs**: from the end of the sessions until install.sh is through, the copy and the images' first build among it, so some minutes. The old version cannot serve on beside it: it has the ports and the broker.
- **A session the script could not end** is copied as one that runs. It has no container in the stack, so the new sandbox service takes it as stopped at its start (SBX-49), and it can be resumed like the others.
- **The old directories** stay as they are, for whoever wants something out of them, and are never read again. To go back to the version before is to check it out and run its two installers: what lies there is what it goes by, but for the settings, which never moved.
- **A project's data** could be put into `~/.local/share/claude-sandbox/data/<project>` by hand. What is there is copied; what is put there later reaches no sandbox. The user decided so. The version before kept it below `$XDG_DATA_HOME` where that was set: whoever has it there moves it to `~/.local/share` first, as the script's head and the README say.

## How a run boots

```
a driver (run.sh, the web UI, the orchestrator) hands the sandbox service the run's arguments and environment
  ├─ the user's executor, for the sandbox service (the job `plan`: the driver interface, src/interfaces/driver/host/runs.py): loads
  │  the project's file, resolves the agent and the enabled plugins, validates config + capabilities, reads the
  │  files the run needs: the run's plan (USR-02). The sandbox service makes the
  │  run's own network and starts the run's container, whose holder starts the run's process; all below happens in there
  ├─ works out the run's own branch name once when the run is created and keeps it with the run (SET-78);
  │  a resumed run takes it from there (SET-79); hands RUN_BRANCH (--branch's, else that one, SET-80)
  ├─ opens the run on the services it needs and holds it open there (open_run: its id, its environment, what each needs:
  │  the credentials service the timed credentials and token providers the catalog declares); has the
  │  run's credentials, a secret, mounted at /run/credentials (ro)
  ├─ the host stage: the run's job, in the run's executor's container (one Python process, no shell, alive until the container is
  │  gone or the run is no longer held open; the on_exit hooks run then, or within 5 s of a HUP/INT/TERM, PLG-41)
  │    ├─ the agent's agent.py on_home hooks, each enabled plugin's host stage in priority order (its plugin.py's
  │    │  on_start hooks), then the agent's agent.py on_start hooks, all in this process, each with its own
  │    │  token, add to the run's spec in the sandbox service over the wire
  │    ├─ runs what they left for after (after_host_stages), in the order registered
  │    └─ asks the npm registry for the agent's latest version, where none is pinned (SET-02), and passes it on as the build arg AGENT_VERSION:
  │         the run's own container has no way out to ask it (NET-04)
  ├─ the credentials service mints the timed credentials (each mint a job; asking the token interface's
  │  providers, each a job too, where a plugin's mint asks for a token another provides) and refreshes them;
  │  a plugin puts and removes others at any time (put_credential, remove_credential)
  ├─ asks for the run's container (SBX-03); the sandbox service does the rest, through the runtime port → the Docker broker:
  │    image.build with AGENT, ENABLED_PLUGINS, … as its args (skipped when nothing it reads changed); the agent's networks
  └─ workload.run → entrypoint.sh (root; layer 2); its terminal or pipes carried to the run's process (workload.attach)
       ├─ the agent's user takes your uid, /workspace is chowned to it
       ├─ root-stage.sh (the driver interface's)
       │    ├─ each enabled plugin's root-init.sh (setup that needs root: trust store, dockerd, packages)
       │    └─ merges settings-base.json + plugin settings.json → the agent's managedSettings path (0444)
       ├─ `setpriv` to `node`
       └─ agent-setup.sh (node; layer 2) → agent-stage.sh (the driver interface's)
            ├─ opens the briefing with the role's, bridges the credential proxy's routes to their loopback ports (tunnels, CPX-08)
            ├─ the agent's agent-init.sh (seeds its own config for a non-interactive boot)
            ├─ each enabled plugin's agent-init.sh (auth, /workspace, guardrails, briefing)
            └─ the agent's launch.sh → $AGENT_LAUNCH_CMD + flags + [briefing]
                                       (run.sh --chat: → chat.mjs on the sandbox's own Node, the agent behind its chat bridge)
```

## The agent interface

| Path in `agents/<name>/` | Runs as | When |
|------|---------|------|
| `agent.json` | — | the manifest: `managedSettings`, `authTypes`, `git`, `settings`, `signIn`, `signedIn`, `suggest`, `takes`, `models`, `userFiles` ([below](#user-files-of-an-agent)) |
| `agent.py` | you | in the run's executor's container, or without a run in the user's: `register(api)` |
| `install.sh` | root | image build |
| `agent-init.sh`, `launch.sh` | `node` | container, before the plugins' agent stage / last |
| `chat.mjs` | `node` | the chat bridge, speaking `chat-wire.mjs` |
| `host/*.py` | you | the host helpers `agent.py` uses (`routes.py`, `credentials.py`) |
| `web/index.tsx` | browser | its part of the web UI |

<a id="user-files-of-an-agent"></a>
**`userFiles`** (USR-17, AGS-14, AGS-15; part 4.3a): what an agent's code may have the user's executor copy, read or write for a run, each `{env?, default?, kind, writes?}`. They are too large for a plan, or change while
the run goes on, so they are named in it and never carried:

| Agent | Declares |
|---|---|
| claude | `{"env": "CLAUDE_HOME_DIR", "default": "~/.claude", "kind": "directory", "writes": [".credentials.json"]}`, `{"default": "~/.claude.json", "kind": "file"}` |
| copilot | `{"env": "COPILOT_HOME_DIR", "default": "~/.copilot", "kind": "directory"}` |
| deepseek | none |

The driver interface works out the paths as the run is planned (an entry without `writes` comes to `writes: []`: nothing in it may be written), and the run's process hands them to the agent service with `open_run`. The service compares names alone: a path is one of them, or lies below a directory of them as it is written, without `..`.
Where a link on the way leads is the user's own affair (a `~/.claude` kept in a dotfiles repository), but for the sandbox's own places, which the jobs still refuse to follow one into.
`writes` matters most: an agent's config directory holds hooks and settings that the user's own agent runs on the host, so whoever could write any file there could run anything there.

What the driver asks of an agent goes to the agent service, whose jobs run what the manifest declares (AGS-11, AGS-12). Its
ops of the driver alone, beside the runs' four:

| Op | Takes → answers |
|---|---|
| `signed_in` | `agent` → `true` or `false` |
| `sign_in` | `agent` → a stream: `{"building": <text>}` while [the agent's image](#an-agents-sign-in) is built for it, last `{"link": <text>}`, the link it prints |
| `sign_in_code` | `agent`, `code` → once signed in, what failed of the after-sign-in hooks, a text (empty: nothing) |
| `suggest` | `agent` → the JSON object it prints |
| `models` | `agent`, `group` → `{agent, models: [{id, name}]}`, or `{agent, error}` |

## The plugin interface

| Path in `plugins/<name>/` | Runs as | When |
|------|---------|------|
| `plugin.json` | — | the manifest, read before anything else |
| `plugin.py` | you | in the run's executor's container, or without a run in the user's: `register(api)` |
| `install.sh` | root | image build, if the plugin is enabled |
| `root-init.sh`, `agent-init.sh` | root, `node` | container stages (POSIX `sh`, sourced) |
| `settings.json` | — | merged into the agent's managed policy |
| `bin/`, `tests/` | — | helpers, tests (left out of the image) |
| `web/index.tsx` | browser | its part of the web UI, bundled with the pages (left out of the image): what it adds to a session's chat, and pages of its own, each shown for a session in a browser tab of its own (`/page#<id>/<plugin>/<page>`); it is given the session's tool calls with what went in and came back (WEB-282, WEB-283) |
| `web/package.json`, `web/package-lock.json` | — | its web part's own JavaScript dependencies: the web build installs them as the lock file pins them and bundles them into the pages, never in the core's `web/package.json`, and the pages load nothing of them from elsewhere (WEB-289..WEB-291, SEC-85) |

**Manifest keys:** `name`, `description`, `title`, `priority` (default 50), `enabledBy` (`switch`\|`settings`), `requiredAgent`, `requiredEnv`, `sibling`, `scope`, `section`, `settings` (a setting, or a list's `items` or an object's `fields`, may give `keysFrom`, which the catalog resolves into `keys`: see [Settings](#declaring-settings)), `demo`, `authTypes`, `suggest`, `hostPackages` (the Debian packages its host code needs, STK-05), `hostFiles` (the user's files its hooks read, each `{env, default, kind}`, [in the run's plan](#a-runs-plan), USR-03), `operations` (the operations the plugin provides, each with what it takes and answers: PLG-68) and `events` (for each source with an events function, the event names it emits: PLG-68).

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
| sandbox | `pass_env`, `pass_value`, `pass_files(container_dir, files)` (PLG-70), `pass_volume(volume, container_dir, read_only=False)` (a volume a service handed it, by its name, a text such as `plugin/<plugin>/<RUN_ID>/<name>`, PLG-71), `pass_data_dir` (the project's data directory, a volume the sandbox service names, makes where missing and mounts, SBX-09), `pass_feature`, `pass_build_arg`, `sibling_pass`, `plugin_siblings`, `plugin_spec`, `workspace_mirror` (the mirror, a volume), `plugin_volume(name)` (a volume of the plugin's for the run, SBX-37), `runtime(op, args)` (an operation of the [runtime port](#the-runtime-port), but [none on networks, volumes or secrets and no stream](#what-a-plugin-may-ask), SBX-11, SBX-12, SBX-40, SBX-41, SBX-43), `register_container(spec)` (a container tied to the run's session, `outbound: True` in it for a way out, SBX-13, SBX-14), `start_process(name, command, serves=port)` (a program of the plugin's that outlives the hook, in a container of its own, which the agent reaches at the plugin's name with the secret under `/run/claude-sandbox`, SBX-38, SBX-39) |
| credentials | `put_credential(name, data)`, `remove_credential(name)` (CRED-02, CRED-03), `token`, `has_token` |
| plugin data | `data.put`, `data.get`, `data.list`, `data.remove`, `data.append` (DATA-02, DATA-03), `data.runs` (which of the plugin's runs are open, DATA-13) |
| agent | `agent_home_spec`, `agent_auth_provide` |
| credential proxy | `credential_proxy_serve` |
| delegation | `delegation_serve` |
| none (the run job's own) | `config`, `die`, `env`, nothing of the tokens: a process it starts with `start_process` finds its own |

There is no `pass_mount`, no `pass_socket` and no `pass_port`: a hook knows no path or port of the host. There is no `register_credential` and no `credentials_dir`: a plugin puts, removes or declares its credentials, and the credentials service alone writes `/run/credentials`.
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
docstrings and test code may name them, until step 6.1 of [stage 6](#stage-6) puts one check of every name in its place (CMP-07).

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
| `driver.json` | — | read by the installers: `launchers`, and `flags`, each with the option of [the stack's](#the-stacks-options) it becomes and the flags it excludes |
| `setup.sh` | you | `install.sh`'s install hook, for what a manifest cannot declare; no driver has one any more |
| `main.py` | you | the program: the cli's on the host, the others' in their containers, whose command, networks and mounts the compose file's template has (STK-30) |

## The credential proxy

```
 CREDPROXY (a container of the stack)                       CONTAINER (the agent's, or one beside it)
 credential_proxy_serve NAME ROUTES (+ the run's env)       credential_proxy_forward (before agent stages)
   └─ a route set per run; adds the credential, enforces       forward.py: a loopback port per route; each connection
      allowMethods / allowPaths; HTTP data plane                 there a tunnel (CPX-07), with the container's own key
        ▲  ◄──── the agent's network, or the container's own ────  agent sees containerEnv,
        │                                                          credentialEnv = "proxied-on-the-host"
        │ auth.credential: the entry as it is now, from the user's executor (user-files, UPX-29)
        │ auth.provider (an agent's or plugin's code): a job per mint, its credential reused for the
        ▼ time its answer gives, until a file it names changes (CPX-03)
      provider job (the run's executor's) ── a refreshed user login → the agent service has it written (AGS-08)
```

A route set lives from its run's `serve` until `stop` or the run's close; its `${VAR}`s and proxy variables come
from the run's environment handed with `serve` (CPX-02). `auth.credential` the proxy takes from the
authentication file as it is at each request, through the user's executor (UPX-29, USR-05); only `auth.provider` is plugin or agent code, and runs as a job.
So a changed `auth.credential` goes with the very next request, since it is asked for with each, and a changed login within 2 s, since its file is watched
(AGT-13, CPX-03): asking for the file with each request would take the login's lock each time.

<a id="a-providers-authentication"></a>
**A provider's authentication.** A provider whose `options` name one (`credential`: a `claude-token`, a `copilot-token`) may not open the authentication file, and finding it in the run's plan would leave a
running run on the token of its start. So the proxy asks for the entry with each request, as for `auth.credential`, hands the job
what `get` answered on its standard input, where the provider's `core.credential` finds it, and reuses the job's answer only while the entry is the same.
A provider's `files` are `{path: version}`, or a list of paths, which it is then asked for once more as they are first watched.

<a id="the-lock-of-a-refreshed-login"></a>
**The lock of a refreshed login.** The provider asks for it, the user's executor takes it (AGS-08, AGS-13):

```
 provider job (as agent:<name>@<run>)          agent service                      user's executor: user-login
   │ the login lapses: login_lock {path} ────►  │ ──────────────────────────────►  │ flock on the file's directory, waiting for
   │ ◄─ a stream: the file, read under the lock │ ◄──────────────────────────────  │ whoever has it (the user's own CLI, too)
   │ refreshed meanwhile? then use that, and let go
   │ refresh it at the login's server
   │ ─ agent_login_put {path, key, value, entry?} ► ──────────────────────────────►  │ replaces the file, keeping its other keys
   ▼ the stream ends, or the provider's job does ─────────────────────────────────►  │ the lock goes with the job
```

| | Takes → answers |
|---|---|
| `login_lock`, a stream, the agent of a run's alone | `path` → `{"ok": {"file": <the file's text, or null where there is none>, "version": <its version>, "fixed"?: <why it is not to be written: a link, not the user's>}}` once the lock is had; no event follows, and the lock goes as the stream ends |
| `agent_login_put`, the agent of a run's alone | `path`, `key`, `value`, `entry?` → `{"ok": {"version": <the new file's>}}`; `refused` where the caller's identity holds no lock on `path` by an open `login_lock`; `failed` where the file is a link or no JSON object, which it leaves as it is, saying nothing of what it holds |
| the job `user-login`, on its output | `{"file": …, "version": …, "fixed"?: why it is not to be written}`, then for each write `{"ok": true, "version": <the new file's>}` or `{"error": why}` |
| the same, on its input (`say`) | `{"write": {key, value, entry?}}` |

A provider also reads its login so (Copilot's `config.json` and Claude's `.claude.json` among them): it takes the lock, reads and lets go, since nothing in a run's executor may open the file (USR-01).
The paths of `user-login` and `user-tree` are the agent's code's to say. So both jobs refuse one that leads into the settings directory or the services' keys and state, and the agent service passes on
none but what the agent's manifest declares ([`userFiles`](#user-files-of-an-agent)): once a run's code is in a container, any other path would be a way out of it.

**Which authentications a run may use** (CPX-09; part 4.3a). A route names an entry of the authentication file, and the credential proxy puts its key on requests to an upstream the same route names; a provider's options name one too, which the job
is then handed. Both are the run's code's to say, so without a limit one run's plugins could spend, or read, every authentication the user has. The proxy therefore takes from a run the names in its plan alone (`user.entries`), at `serve`.
At `serve` too it refuses an upstream on the host's loopback (CPX-10), so that the run stops with the reason in place of answering its agent 502.

Nobody waits in a circle: a provider waits only for the lock, the service and the executor for no provider, and a provider that hangs is
killed after 30 s, its stream and so the lock going with it (CPX-04).

Route keys: `allowMethods`, `allowPaths`, `auth.credential` \| `auth.provider` + `auth.options`, `stream`, `brief` and `containers`.

## The polling service

```
 web UI server ───────┐  driver interface `views` (the driver alone):
 orchestrator driver ─┘  hello · get · subscribe · want · refresh · action · status · suggest   (the service interface's wire)
                         provided(project, name, arg): the one enabled provider's action (PLG-58)
                         subscribe streams the view and, beside it, the project's events {name, branch, fields}
          ▼
 polling service (L3, a container of the stack)   at its address (poll)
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
`hello` where the service knows its own, else at its first request held (POLL-22). A run's process names the directory its driver had ([a run's plan](#a-runs-plan)).

**Whether a project's file is there** the service cannot look up itself (USR-01). The user's executor says so, a version `null` meaning that it is not:

| When | By |
|---|---|
| a request names a project the service does not poll (POLL-48) | the worker `user-files`: `{"look": <the project file's path>}`, the path made of `paths`' `projects_dir` and the name, once that is a sound one. `null`: refused (POLL-25), and nothing else runs for the name. Without an executor for 10 s: `failed` (JOB-06) |
| the service polls the project (POLL-27) | the same worker's `{"changed": path, "version": null}` for the project's file; for the group's or this machine's settings that is a change like any other |
| a catalog is made meanwhile (POLL-27) | the job `catalog`, also as it fails: `null` for the project's file in its `files`. That is a project gone, not a catalog that failed (POLL-30) |

A project that is polled needs no `look`, so `get` is answered from memory as ever (POLL-14); one that is gone is polled no longer, so the next request that names it asks anew.

## The web driver

```
 request, from the web server → front.py (guard · plugin servers · demo subdomains)
         → api/     HTTP only; shapes in api/models.py → web/src/api/schema.ts (generated)
         → domain/  plain Python, no HTTP; shared state in domain/state.py; the settings asked for here
         → infra/   where the checkout and the built pages are
         → driver interface
```

The API lives under `/api` (`/api/openapi.json`, `/api/docs`), as JSON in and out; an error is `{"error": …}` with status 400, 404, 405, 409 or 500.
Resources are `state`, `projects`, `sessions` (with `events`, `messages`, `model`, `effort`, `questions`, `tasks`, `sides` and plugin `commands`), `roles`, `groups`, `settings`, `auth`, `agents/<name>/sign-in` and `server` (the commit it runs and the commands that update it, WEB-335).

It runs in [its container](#the-web-uis-container) behind the web server, which has the pages, and has no file of the user's: its `domain/` asks the sandbox service for the settings, through the driver interface's `settings` (USR-19).
Started from a checkout by `serve.sh` it hands out the pages of `web/dist` itself (WEB-343): for a developer, the pages' tests in a browser, and this repository as a session's demo. The host image has none.
**Such a server cannot use the installed stack.** Since the keys and the environment file are root's (steps 5.6 to 5.11), the home has neither, and of the services the sandbox service's port alone is on the host. Without an environment file at its place in the home the server refuses to start, naming it (INST-91); with one but without a token it hands out the pages, and what needs a service
is answered with an error that names the token's file (SEC-100). It works with services of its own: their addresses in `CLAUDE_SANDBOX_SERVICES`, and a file and a token at their places in its home, as the tests give it. That is how it is meant: there is no way around it.

## The runtime port

What the services ask of whatever runs the containers and builds the images (layer 2, `src/orchestration/host/runtime.py`,
RTM-01..RTM-19). A caller names no backend. The port checks a request's fields, hands it to the adapter of its one
backend, Docker, and answers in its own terms.

```
 L3 services → L2 runtime.py (the port: terms, checks, error kinds)
                 └─ docker.py (its Docker adapter: the port's terms ↔ the broker's operations)
                      ├─ /run/claude-sandbox/broker.sock (only NAME) → L1 broker.py (root) → Docker
                      └─ your own docker (unix socket only), where there is no broker
```

Which of the two is the service's own environment to say, never a run's (RTM-02): an `env` that comes with a request is no part of the choice.

**A service without the broker.** In the stack the sandbox service alone has the broker's socket (SEC-111). The agent and the credentials service use volumes and secrets
alone, which are the adapter's own files in the directories they have mounted, and need no Docker; an operation that does need it answers them `failed`. Two things follow:

- **A home copy's last remains.** What a container wrote as another user the agent service cannot remove: that takes [a throwaway container](#removing-a-volume). So it removes what it can and says nothing of the rest, and the
  sandbox service, which the driver tells next that the run is deleted (`SERVICES` has that order), removes the volume `home/<agent>/<RUN_ID>` with whatever is left (AGS-05, SBX-47). For that, and to
  see whether a home copy it is asked to mount is there, it has `agent/homes/` mounted too.
- **Another service's secret in a mount** (the run's credentials). Its directory is not in the sandbox service's container, so the adapter there hands the broker the place without looking or making it, and the
  broker, which opens it on the host, refuses one that is missing. The credentials service makes the secret, empty, as the run opens (CRED-01).

A **workload** is one program with its own root filesystem, started from an image: a container on Docker, a pod of one
container on Kubernetes. It is named by its `name`; its `id` is the backend's own and opaque. There is no state between
made and started, and none of the port's operations needs one. A **network** is a named group of workloads that reach each other
by name, a **volume** named storage that outlives a workload, a **secret** a set of named values a workload reads as files.

| Operation | Takes → answers | On Docker (the broker) | On Kubernetes, later |
|---|---|---|---|
| `workload.run` | a workload → its name, once it is started | `sandbox.create`, `sandbox.start` | create a pod |
| `workload.attach` | name, `start` (`{out, err}`: for each output how many of its first bytes to leave out, a whole number from 0 on, by default 0) → a stream both ways: `{"out": <bytes>}` and `{"err": <bytes>}`, each output [from its own count on](#what-an-attachment-gives), last `{"exit": <status>}`; to it `{"in": <bytes>}`, `{"size": [rows, columns]}`, `{"signal": <number>}`; [no end of input](#no-end-of-input). The workload does not notice an attachment's end (RTM-16) | `sandbox.attach` | attach, and the log for what came before, joined by each output's count |
| `workload.watch` | `labels` → a stream: first the list of the workloads there are, each as `workload.inspect` answers it, then `{"started": <workload>}`, `{"ended": <workload>}` (its `exit` the status) and `{"removed": <name>}` (RTM-15) | `sandbox.watch` | watch |
| `workload.exec` | name, `command` (a list: the whole argv), `user`, `workdir`, `input` → `{exit, stdout, stderr}` | `sandbox.exec` | exec, `user` and `workdir` set by a wrapping command |
| `workload.list`, `workload.inspect` | `labels`, or a name → a list of workloads, or the one: each exactly `{id, name, image, state, exit, started, labels, networks, mounts}`; `exit` the status once it has ended, else none; `state` one of `waiting`, `running`, `ended`, `networks` `{<network>: <address>}` | `sandbox.list`, `sandbox.inspect` | list, get |
| `workload.log` | name, `tail` → its output, a text | `sandbox.logs` | log |
| `workload.remove` | name; ended first where it runs → `true`, or `false` where there was none | `sandbox.remove` | delete |
| `image.build` | `name`, `context` (a context directory) or `recipe` (a recipe's text: a Dockerfile), `args`, `labels`, `newest_bases` → `{exit, output}`, also when the build fails | `image.build` | a builder and a registry |
| `image.list`, `image.remove` | `name` or `built`; `ids` → a list of `{id, names, labels, created}`; the list of the ids removed | `image.list`, `image.remove` | the registry |
| `network.create` | `name`, `labels`, `outbound` → nothing; one of that name and kind that is there already is kept, one of another kind an error | `network.create` | a NetworkPolicy that lets in the pods with the network's label alone, and out only where `outbound`; names through a headless Service |
| `network.connect`, `network.disconnect` | `network`, `name`, and to connect `aliases` → nothing | the same, the workload as `id` | the network's label on the pod, or off it |
| `network.list`, `network.remove` | `labels` → `[{name, labels, outbound, members}]`; `name` → `true` or `false` | the same | list, delete |
| `volume.create`, `volume.list`, `volume.remove` | `name`, `labels` → nothing, one that is there kept as it is; `labels` → `[{name, labels}]`; `name` → `true` or `false` | the adapter's own: a directory ([below](#volumes-and-secrets-on-docker)); what another uid wrote is removed by [a throwaway container](#removing-a-volume) | a PersistentVolumeClaim |
| `volume.path` | `name` → where the calling process sees it | the directory | where the caller's own pod mounts it |
| `secret.put`, `secret.remove` | `name`, `key`, `data` (bytes, at most 640 KiB); `name`, and `key` or none for all of it | the adapter's own: a file | a Secret, patched |
| `runtime.info` | → `{nested_containers, tun, kvm}`: `true` or `false`, `kvm` the ID of the device's group or `false` (RTM-05) | `host.info` | the cluster's runtime classes and device plugins |

| A workload's field | Means | On Docker |
|---|---|---|
| `name`, `labels`, `image` | what it is called, whose it is, what it starts from (an image's name or id) | the same |
| `command`, `args` | the program in place of the image's own, a string (one program; `workload.exec`'s `command` is a list, the whole argv); its arguments, a list | `entrypoint`, `command` |
| `env` | its environment, every value a secret (SEC-92) | `env`, in the API's body |
| `user`, `workdir` | whom it runs as (always a string: a name, a uid or `uid:gid`), where it starts | the same |
| `mounts` | a list of `{source, target, readonly}`; `source` is `{volume, path?}` (whole, or a path in it, RTM-12) or `{secret, keys?}`, always read-only | `mounts` |
| `features` | more than a plain workload has, a list of names: `tun`, `net_admin`, `kvm`, `nested_containers` (container engines of its own inside) | `tun`, `net_admin`, `kvm`, `sysbox` |
| `networks` | the networks it is on from its start, a list of `{name, aliases}`; none: it reaches nothing and nobody reaches it. There is no field `network` | `networks` |
| `terminal`, `input` | it has a terminal; its input stays open for the caller | `tty`, `interactive`; the input outlasts an attachment (`StdinOnce` false) |
| `unprivileged` | no capability, and no way to gain one | `drop_capabilities` |
| `reaper` | an init process as its PID 1 (AGT-89) | `init` |
| `cleanup` | gone by itself once it has ended; without it, kept with its exit status and output until it is removed (RTM-17) | `remove` |
| `host_services` | the host's own services answer at `host.docker.internal` | `host_gateway` |

**How a service uses it**: `Runtime(env)` is the port over the backend RTM-02 chooses, and `.ask(op, args)` carries out one operation. A stream
operation answers an object that is iterated, gives each item as it comes and is ended by `.close()`, from any thread; an attachment's
has `.send({…})` too. A watch whose backend goes away raises `failed`. `Runtime.over(backend, env)` is the port over the class
`Adapter` of `src/orchestration/host/<backend>.py`: for the contract test alone (RTM-18), never for a service.

<a id="what-an-attachment-gives"></a>
**What an attachment gives** (RTM-16). Each output is counted on its own. A workload with a terminal has one output, `out`.

- **`start`** has this one form, for a terminal too (`{"out": 4096}`), so that the port can check it without asking what the workload
  is. A key left out is 0, and `start` left out is both. A plain number, a negative count or any other key is `refused` (RTM-03).
- **A client's counts.** An event holds bytes of one output and no position. A client's count of an output is the count it
  attached with plus the length of every piece of that output it has got since; it attaches again with those two counts.
- **Order.** Each output's bytes come once each, in their own order. Between the two outputs none is promised: a piece is passed on
  as the backend hands it over, so what comes live comes about as it was printed, and what was kept may come in another order,
  and in another one the next time. No backend can say how two outputs lie to each other where a piece is not whole yet.
- **Output without a newline** (a prompt, a terminal's redraw) reaches whoever is attached as it is printed within 5 s; it does not wait
  for its newline. The one exception is a backend that did not see the workload start (it was itself started again since): it may hold
  such output back, but never lose or double a byte of it, until it knows where in the output it is again. On Docker that is
  [the next newline](#an-attachment-on-docker).
- **A count beyond what the backend has kept so far** is no error: a client may have got a piece live that is not in the log yet.
  That output goes on once it has passed the count.

<a id="no-end-of-input"></a>
**No end of input.** The port cannot tell a workload, by an attachment, that its input is over. Docker closes a container's input only with
its first attachment (`StdinOnce`), and RTM-16 wants the input to outlast each. So `eof` is no part of `workload.attach`. A caller that
needs an end of input has these:

| Needs | Does |
|---|---|
| a program that reads its input to the end | `workload.exec` with `input`, which ends after it |
| a program that is to read nothing | starts it without `input`: it finds the end at once |
| to end a program on a terminal's input | sends the terminal's end-of-file character (`{"in": b"\x04"}`) |
| to end a workload that runs | an agreed last line, `{"signal": …}` or `workload.remove` |

A session does not need it: the holder's `eof` closes the input of the run's process, which from part 4.2 on has nothing to pass on for it;
the hang-up that comes with it is sent on as a signal (SBX-10), and the container is removed.

An operation that does not succeed answers one of the kinds `refused`, `not_found` and `failed` (RTM-04), which are kinds of
the service interface's too, so the sandbox service hands them on as they are.

<a id="volumes-and-secrets-on-docker"></a>
### Volumes and secrets on Docker

The Docker adapter keeps both as directories of [the stack's volume](#the-stacks-volume), at the places its container sees them, which are those the sandbox had in the home before it had volumes, and hands the
broker the directory as a mount's source, which it checks as ever and opens in the volume (RTM-13). The table is the adapter's alone; a service names volumes and secrets.

| Name | Is | Place |
|---|---|---|
| volume `home/<agent>/<RUN_ID>` | a run's copy of the agent's home (agent service) | `~/.local/state/claude-sandbox/agent/homes/<agent>/<RUN_ID>` |
| volume `workspace/<RUN_ID>` | a run's mirror (sandbox service) | `~/.agent-workspaces/<repo>-<date>-<RUN_ID>`, [found by its end](#a-mirrors-place) |
| volume `data/<project>` | a project's data (sandbox service) | `~/.local/share/claude-sandbox/data/<project>` |
| volume `plugin/<plugin>/<RUN_ID>/<name>` | a plugin's own (sandbox service, SBX-37) | `~/.local/share/claude-sandbox/plugins/<plugin>/<RUN_ID>/<name>` |
| secret `<service>/<name>` | a run's credentials (credentials service); tokens, plans and `pass_files` (sandbox service) | `~/.local/state/claude-sandbox/<the service's directory>/secrets/<name>/<key>`, 0600 in 0700, put by a rename; a run's credentials where they were, `credentials/runs/<run>/credentials/` |

A volume's labels lie beside the state, in `~/.local/state/claude-sandbox/volumes/<name>.json`, a `/` of the name as `+`. A directory without
such a file, one from before stage 4, is a volume without labels. `volume.list` without `labels` answers every directory at these places.

<a id="a-mirrors-place"></a>
**A mirror's place.** The name says the run alone, so the sandbox service gives the rest as labels of `volume.create`: `claude-sandbox.repo` and
`claude-sandbox.date`, MIR-01's `<repo>` and `<date>`, from the run's environment. The adapter

- takes the directory whose name ends in `-<RUN_ID>` where there is one (the first by name), whatever the labels say, else makes
  `<repo>-<date>-<RUN_ID>`: `repo` and today (UTC) for a label left out, `refused` for one that holds a `/`, a `:` or a NUL;
- reads the two labels of a mirror off its directory's name, so that `volume.list` gives them for a mirror of any age;
- removes with `volume.remove` every directory of that end, and takes one of another form (`the-users-own`) for no volume.

So a mirror left behind is found and removed (MIR-04, MIR-11). To reuse one emptied (MIR-03) the service removes it and
makes it again with the labels it had, which gives the same directory. The place is no state of the storage port (STO-12).

<a id="removing-a-volume"></a>
**Removing a volume.** The adapter first removes the directory as the user. Where something is left, what a container wrote as another user, it runs
a throwaway container: root, no network, that volume alone mounted, `find <mount> -mindepth 1 -delete`, for 50 s at most. Then it
removes the directory. Its image is the newest the sandbox's run built that is the user's (`image.list` with `built`: the
label `claude-sandbox.inputs`); the caller names none, and it pulls none. With no such image, or where something is still left, the
answer is `failed`, naming the directory, which MIR-05's and MIR-10's messages take from it; what is left stays a volume, to be removed another time.

A mount of a secret is the directory, so that a value put later shows (RTM-14); on Kubernetes a changed Secret reaches a pod after up to a minute, so
that adapter would have to do more to keep the 10 s.

<a id="not-neutral-yet"></a>
### Not neutral yet

| Term | Why | Goes |
|---|---|---|
| `volume.path` | a service writes files into a volume it has mounted itself; the port does not carry them | open: right wherever the service's container mounts the volume |
| `host_services` | the name `host.docker.internal` is Docker's, and what runs in a sandbox uses it | open: no stage removes it |
| `image.build` | it builds where the workloads run, and an image is found there by name or id, with no registry between; its `context` is a directory as the calling process sees it (RTM-19) | with the second backend |

### The Docker broker

The Docker backend, layer 1 (`src/broker`). Its operations are its own, in Docker's terms.
It runs as root from `/usr/local/lib/claude-sandbox`; `sandbox.create`, `network.create` and `network.connect` become bodies for Docker's API, every other
operation a checked argv. It speaks `/v1.41` still, which makes isolated networks on Engine 28 (lab/030).

| Op | Takes | Checked beyond the fields' types and the caller's uid |
|---|---|---|
| `sandbox.create` | name, image, env, mounts, features, networks (`[{name, aliases}]`), user, workdir, entrypoint, command, labels, … | the image's tag or id, the mounts' sources, as before. It looks at the image itself, and goes by [the labels the container would have](#whose-a-container-is), its image's included, wherever this row names a label (SEC-119). **New**: each network is the caller's (SEC-106); one of the sandbox's own containers (a label `claude-sandbox.kind` of `run`, `executor` or `plugin`) must have the host image, the caller's uid, `drop_capabilities` and no feature, and gets from the broker by itself, no field of the request asking for it, a read-only root with a `/tmp`, `ip_forward=0`, `rp_filter=1` and the journal for its log (SEC-107, SEC-110, STK-11); `kind: service` and `claude-sandbox.service` it takes from nobody (SEC-119). **Gone**: `network` with Docker's shared `bridge`, and `ports` |
| `sandbox.start/stop/remove/exec/inspect/logs/list` | your own containers only | as before; of the stack's containers `inspect`, `list` and `watch` alone, and the two `network` operations (SEC-119): the sandbox service has no command to run in another service |
| `sandbox.attach` | id, `start` | `start` as the port's, `{out, err}`; your own. Docker's log and its live attach stream, both read through Docker's API, whose frames say which output a piece is of, [joined for each output by its count](#an-attachment-on-docker). Of the client's frames `in`, `resize` and `signal` |
| `sandbox.watch` | labels | your own alone: Docker's events, each answered from an `inspect` |
| `network.create` | name, labels, `outbound` | everything else is the broker's: the owner's label, Docker's name `cs-<uid>-<name>`, a `/28` from its range (INST-144), `EnableIPv6: false`; isolated: `Internal`, both gateway modes `isolated`. Read back before it answers: these options, and no address of the host's on an isolated bridge. Never by the recorded gateway, which some engines leave empty for an open network too (lab/030). At most 1024 networks for a user (SEC-105) |
| `network.connect`, `network.disconnect`, `network.remove`, `network.list` | `{network, id, aliases}`, `{network, id}`, `{network}`, `{labels}` | both the caller's by their owner's label, which the compose file gives the services' containers too (SEC-106). `remove` has every container leave first, those that do not run too, which Docker does not name as members and which could never start again without the network |
| `stack.up`, `stack.restart`, `stack.status`, `stack.token`, on [the stack's own socket](#the-stacks-options) alone (SEC-123) | `up`: [the options](#the-stacks-options), or nothing for those it has; `restart`: `{container}`, a name of the file's; the other two nothing | root's compose file alone, the name one of its containers (SEC-108); each option (SEC-122); the sources opened as a mount's (SEC-109); a published port that another program has is `failed`, naming it (STK-17), and so is an image that cannot be fetched (STK-35), before anything changes. `up` and `restart` answer nothing. `status` answers `{template, docker, options, containers: {<name>: {running, ready, since, image}}}`: the version of the file's template (an integer), Docker's version, the options without a secret, and of each container whether it runs and is ready, when it started and its image's ID. `token` answers the driver's token, to a process of NAME's uid alone (SEC-125) |
| `image.build` | tag, build_args, labels, target; the build context as a tar | as before |
| `image.list`, `image.remove`, `host.info` | — | `image.remove` removes an image that the sandbox's run built (INST-136), and one without a name that this broker built for the same user (SBX-53); never one a container uses. `host.info` answers `{runtimes, version, tun, kvm}`: `tun` `true` or `false`, `kvm` the ID of the device's group or `false` |

**Where a mount may come from** (SEC-118). The caller is a container that names a source by the path it sees itself. The broker takes only what lies in one of these directories, never the directory itself, and opens it in [the stack's volume](#the-stacks-volume), component by component, a link on the way refused. No path of the host is a source any more:

| Directory, as the caller names it | In the volume | For |
|---|---|---|
| `~/.agent-workspaces`, `~/.local/share/claude-sandbox` | `workspaces/`, `data/` | mirrors; projects' data and plugins' volumes |
| `~/.local/state/claude-sandbox/sessions`, `…/agent/homes`, `…/credentials/runs` | `state/…` | the sandbox service's secrets; home copies; the runs' credentials |

The tests give a broker of their own more with `--allow-root`, as before.

**The networks' range** (INST-144). install-host.sh writes `--network-range CIDR` into the command of the broker's unit. Without a broker the
adapter makes the networks with the user's own `docker` by the same rules, from the range `CLAUDE_SANDBOX_NETWORK_RANGE` gives in the same form, by
default `10.213.0.0/16` too. For INST-145 install-host.sh compares the range with the host's routes, leaving out those with a prefix
of /0 or /1, and those of networks with the owner's label. In the default route every range lies, and in one of the two halves
`0.0.0.0/1` and `128.0.0.0/1` too, by which a VPN takes all traffic without replacing the default route.
For INST-146 it reads Docker's version with
`docker version --format '{{.Server.Version}}'`.

<a id="an-attachment-on-docker"></a>
**An attachment on Docker** (RTM-16). Neither of Docker's two sources is enough. Its log has every byte from the first one on, but
gets a piece only at its newline, at 16 KiB or at the program's end. Its live attach stream has a piece at once, but only from the
moment it was opened, and does not say where in the output that is. The two outputs lie in another order in the log than
they were printed in (printed: out `a`, err `E\n`, out `b\n`; in the log: err `E\n`, out `ab\n`; measured on Engine 29.10.2). Within
one output both have the same bytes in the same order, so byte *n* of an output is the same byte in both, and they are joined by
each output's count, never by a count of both.

So the process that starts a container (the broker; without one, the process the adapter runs in) opens the live stream before it
starts it, reads it until the container ends, whoever is attached, and keeps at least what the log does not have yet. An
attachment takes what is older from the log and the rest from there. How much more is kept is that process's own matter.

| Output without a newline | Comes |
|---|---|
| printed while someone is attached | within 5 s, from the live stream |
| printed before anyone attached, or between two attachments | to the next attachment, without waiting for its newline: it was kept |
| after a restart of the process that started the container (or to an attachment through another process, without a broker) | with its newline, at 16 KiB or at the program's end, from the log: what was kept is gone, and a live stream opened now begins at a place nobody knows. The first newline printed after it was opened gives that place, in each output on its own; from there on the live stream counts again, and the 5 s hold |
| the container has ended | at once, from the log alone, which then has every byte of both outputs; so for an attachment from any count |

A restart of the broker ends the attachments over it. Their clients attach again with their counts, which may include bytes
the log does not have yet: the log's bytes up to the count are left out, in that output alone.

<a id="the-containers-log"></a>
**A container's log.** Each container but the sandbox's own of a run (kinds `run`, `executor` and `plugin`, whose log is the journal: [above](#what-a-runs-containers-are-handed)), to which nobody attaches, is made with Docker's `local` log driver, whatever the host's default, and
`max-size=8000000t`, `max-file=1`, `compress=false`, `mode=blocking`; without a broker too. `json-file` cannot meet RTM-16: it keeps text, so it spoils bytes
that are none and a character that lies across two of its 16 KiB pieces. `local` keeps every byte. (Both measured on Engine 29.10.2.)

- **Size.** The options are needed: by default `local` keeps five files of 20 MB and drops the oldest, which would lose a byte an attachment
  asks for (of 150 MB printed, 87 MB were left). It takes no "unlimited", so the size is one no disk has. The log grows with what the
  container prints and goes with the container, as `json-file` without a limit did; a limit in the host's `daemon.json` does not hold for it.
- **By hand.** `docker logs [--follow] <name>` works as before. The file under Docker's directory
  (`local-logs/container.log`) is binary: `cat`, `jq` or a log collector that reads `*-json.log` finds nothing of these containers.

The broker never sets `DOCKER_IGNORE_BR_NETFILTER_ERROR` and runs no firewall command. It answers whoever may open its socket: the user, and with the user's uid the
sandbox service's container, the only one that has it mounted (SEC-111).

## The storage port

What the services keep their state through (layer 2, `src/orchestration/host/storage.py`, STO-01..STO-14). A caller names
no backend. The port checks a request, hands it to its one backend, plain files (layer 1, `src/storage/`), and answers in its own terms.

```
 L3 a service: its daemon
      │  opens its own namespace, naming its collections: each one's shape and how many parts its key has
      ▼
 L2 storage.py (the port: terms, checks, limits, error kinds)
      ▼
 L1 files.py (in the caller's own process) → $HOME/.local/state/claude-sandbox, which is the stack's volume there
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

The file backend keeps each item below the service's directory in [the stack's volume](#the-stacks-volume), at the places the services have had since before there was a port, so that no version of the stack has to move what
the one before it kept (STO-12), and [the migration](#migrations) is a copy. This table is the file backend's alone: a service names its collections and
keys, never a file. A collection it does not list lies at `<the service's directory>/<collection>/<key's parts>`. A `/` in a
key's part is a `+` in a file's name.

| Service | Collection (its key) | Shape | Holds | File, under `$HOME/.local/state/claude-sandbox/` |
|---|---|---|---|---|
| each but poll | `runs` (run) | record | an open run: its environment and arguments, and what the service keeps of it (sandbox: its spec and how far its job is; agent: what plugins and agent said; credentials: owners and deadlines; credproxy: its route sets; delegation: with which limits it takes the run's requests) | `<dir>/runs/<run>/run.json` |
| sandbox | `sessions` (session) | record | who a session is | `sessions/<session>/meta.json` |
| | `conversations` (session) | blob | what is known of it, a chat's conversation folded: replaced whole | `sessions/<session>/state.json` |
| | `output` (session) | log | what its process printed; the daemon appends what the holder sends (SBX-27) | `sessions/<session>/out` |
| | `exits` (session) | record | how the process its holder started ended, as the holder said it | `sessions/<session>/exit` |
| | `tied` (run) | record | the containers tied to a run's session | `sessions/runs/<run>/tied.json` |
| | `undelivered` (run) | blob | the prompts that the run's chats ended without, by chat, once the run was resumed in a terminal, until its next chat shows them (SBX-52) | `sessions/undelivered/<run>` |
| | `run-records` (RUN_ID) | record | a run's record, for the driver interface (SBX-17) | `runs/<RUN_ID>.json` |
| | `offers` (`offers`) | record | what each project's agent last offered, for the web UI (SBX-17); not taken over from its place before stage 4, being remembered anew with each chat | `sessions/offers.json` |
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

| What | Where | Why | Goes |
|---|---|---|---|
| volumes, their labels, and secrets: home copies, mirrors, projects' data, plugins' volumes, credentials, tokens, plans | [above](#volumes-and-secrets-on-docker) | file trees and files a container mounts: the runtime port's | stays, in the stack's volume |
| the user's agent login file, the settings, `auth.json` and `auth-files/` | `~/.claude/.credentials.json`, `~/.config/claude-sandbox/` | the user's own; read and written by the user's executor alone (USR-01), which has them mounted | [stage 6](#what-stage-5-leaves-to-stage-6) |
| the environment file, the service key, the driver's and the user's executor's token | `/var/lib/claude-sandbox/<uid>` | [the stack's secrets](#the-stacks-secrets), root's program's | stays |

A run's own sockets, the working copies of `data.path`, the image build's lock, a holder's log and the file with a run's starter's
environment are gone with stage 4.

What a service keeps in memory alone stays there: the polling service's views, the credentials service's and the credential proxy's reused tokens.

### Not neutral yet: what is kept

None of the port's terms names a file system, and nothing a service keeps names a path of the host any more.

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
| Deferred forget | deleting a run's last session forgets it, or keeps it marked deleted while an open item is listed on its branch or a child of it is kept (SVC-53..SVC-56); the sweep's container alone forgets a kept run later (SVC-57..SVC-65), since no service daemon calls another (rule 8) |
| gcp-vm broker | `plugins/gcp-vm/host/broker.py`, one per run, in a container of its own (`run.start_process`, SBX-38), stopped with SIGTERM when the run ends (VM-81), which the agent reaches at a port on its network with the secret of SBX-39; which other run has a broker, and whether its chip still counts, it and the source tell from `data.runs()` and the run's entry `broker.json`, which its exit hook removes, and which counts no more once the run is open no longer (VM-72, VM-83); its keys, known hosts and log in plugin data (ssh reads copies under `/tmp` of its container), the agent's key via `put_credential` / `remove_credential` |
| VPN services (NetBird, AnyConnect) | `plugins/vpn`: the host mints NetBird's setup key and logs in to AnyConnect (`openconnect --authenticate`), handing the container a key or a cookie in `/run/credentials`; the container's `openconnect` routes only the split networks |
| dev-server's and gcp-vm's web UI items | entries of the run in the plugin data service, read back by their sources (DATA-09) |
