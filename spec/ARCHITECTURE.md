# Architecture of claude-sandbox

How the sandbox is built. What it must do is in [REQUIREMENTS.md](REQUIREMENTS.md); how to start, in [README.md](../README.md).
[tests/unit/test_architecture.py](../tests/unit/test_architecture.py) and [tests/unit/test_manifests.py](../tests/unit/test_manifests.py) hold the code to these rules.

It describes the sandbox as it is. How it came to be so, stages 4 and 5 of the restructuring among it, is in the history of this file; what stage 6 makes of it is in [its own section](#stage-6).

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
10. **A plugin or an agent uses its interface and what that may use; a driver uses the driver interface alone.** The one exception: the driver behind `run.sh` starts the runtime port's program `src/orchestration/host/stack.py token`, as install.sh starts it, and reads its token from what that prints. It can prove itself to no service before it has the token, so no op of a service can give it, and the Docker adapter alone opens the broker's socket (rule 28, SVC-88). It starts the program and imports nothing of it (SVC-68).
11. **`src/common` is beside the layers.** Every layer may use it; it uses nothing.
12. **Host and container sides are apart** (`host/`, `container/`). The image copies only `container/`, with one exception: the client half of the service interface, which has no sides (`__init__.py`, `wire.py`, `sealed.py` and `connection.py` of `src/services/interface`), since a container's client is the same as every other (SVC-47, SVC-86).
13. **A driver reads no manifest and runs no plugin or agent code.** It asks the driver interface, whose part a driver's or a run's process imports loads no `plugin.py` or `agent.py` and starts no program of theirs either: that code runs in the [job executors](../src/interfaces/driver/spec/ARCHITECTURE.md#jobs-and-their-executors) alone (SVC-83, SEC-81).
14. **New code goes where its kind lives** ([table](#where-new-code-goes)).

"Uses" means an import, a path into another component, a call of its shell function, or a read of its variable. A comment may name anything.

**Host processes and sessions**

15. **What runs without a run takes its environment from one file** (a driver that has a container, the sweep and the stack's executor): the environment file, a secret of the stack that install.sh hands to root's program. A missing, linked or foreign-owned file stops them; neither systemd nor compose ever reads it. A service's environment is the compose file's.
16. **A session's conversation lives in the sandbox service** (the session daemon); drivers keep none of it.
17. **A run's processes live in containers of the run's own**: the run's container (the session's holder and under it the run's process) and the run's executor's container (its job and its other jobs). No service and no driver starts a process for a run, and the end of a service's container ends none of them (SVC-38, SBX-32).
18. **One run, one session.**
19. **Stopping belongs to the daemon**, through the runtime port.
20. **The session daemon is agent-agnostic.** It knows only the events in `chat-wire.mjs`.

**Plugins and agents**

21. **A plugin's host side is `plugin.py` alone, an agent's `agent.py` alone.** A plugin with `host.sh` or `web.sh`, or an agent with `home.sh`, `host.sh`, `after-sign-in.sh` or `forget-run.sh`, is refused.
22. **What a plugin has for the agent goes through the agent service** (`src/services/agent`).
23. **Long-lived credentials never enter the container.** Short-lived tokens are minted on the host and mounted read-only (`/run/credentials`, a secret of the runtime port); the credentials service alone writes them, a plugin puts, removes or declares them. The one deliberate exception is an AnyConnect service's session cookie, which the server may keep valid beyond 24 hours; the login it comes from stays on the host.
24. **A plugin gets another's tokens only through the token interface**, which names neither plugin; with no provider it goes on without.
25. **Plugin files are root-owned and read-only in the image** (`/opt/plugins`; `bin/` 555, the rest 444). They are guardrails, not a boundary.
26. **Never set the e-mail address that an agent commits with to one you don't control.**

**Services**

27. **The polling service is the one place a project's sources run** (`src/services/poll`). It knows no plugin.
28. **The broker takes typed operations, never a `docker` command line** (`src/broker`). Its clients are the runtime port's Docker adapter (layer 2), in the sandbox service's container, and, on the stack's own socket, install.sh, through that adapter, and run.sh, which gets its token there by a program of the port's that it starts (rule 10), through that adapter too (SEC-123, SEC-125, SVC-88). It builds every option of a network or a mount itself and reads back what it made (SEC-105).
29. **Secrets never appear on a command line.** Container env goes in the API body or on stdin; a caller's token in the environment, on an inherited descriptor, on an executor's connection or in a secret of the runtime port (SVC-32), and never goes to a service.
30. **A driver that serves an API has three layers of its own** (`api/` → `domain/` → `infra/`). Modules are referenced by module name, and `async` stays at the edge.
31. **Container scripts use the standard library only.** Host code runs in the uv environment (`pyproject.toml`, `uv.lock`).
32. **The host is Python; only the installation is bash.** `install.sh`, `install-host.sh` and what they run (a driver's `setup.sh`, `configure-build-cache.sh`) are bash; the launcher `run.sh` and a driver's `serve.sh`, a developer's way to start that driver from a checkout, are POSIX `sh` that start Python; nothing else on the host is a shell script. A [migration script](#migrations) is Python, on its standard library alone, while there is one. The agent's image may have either.

**The services** (see [The service interface](#the-service-interface))

33. **Every service is one daemon per user in one container of the stack, on the service interface** (`src/services/<name>/`, its port and command in `service.json`): one wire over TCP, one set of error kinds, every caller named by its key, runs opened and closed by the driver interface. No gateway stands in front of them. Root's compose file alone defines the stack ([the stack](#the-stack)).
34. **A service alone writes what it keeps.** Its state is in a namespace of its own of the [storage port](../src/orchestration/spec/ARCHITECTURE.md#the-storage-port), which no other service opens; its working files are in its directory of [the stack's volume](#the-stacks-volume) (`$HOME/.local/state/claude-sandbox/<dir>` in its container), which no other container mounts, but for the agents' home copies, volumes that the sandbox service has mounted too, since it alone can have removed what another user of a container wrote (SBX-47). Everyone else asks it through the service client: the runs' records the sandbox service, a run's credentials the credentials service, the web UI's items and a plugin's private state the plugin data service, an agent's home copies and the user's agent login the agent service. What a plugin's container works in is a volume the sandbox service hands it (SBX-37). `tests/unit/test_architecture.py` checks it (SVC-51): a guardrail, like rule 25, not OS isolation.
35. **Plugin and agent code runs only as a job, under a job executor, never under a service or a driver**: one process per call (a run's hooks: one per run; a polling source's calls: one long-lived job worker per source, its calls one at a time), in a session of its own, killed at its timeout with all it started. A service names a job's kind and arguments; the driver interface alone knows the command (SVC-41, JOB-09). A service still knows no plugin.

**The runtime** (see [The runtime port](../src/orchestration/spec/ARCHITECTURE.md#the-runtime-port))

36. **The runtime port's terms name no product.** Docker is known to its Docker adapter and the broker alone (RTM-01, RTM-06). A term that cannot be neutral yet is [listed](../src/orchestration/spec/ARCHITECTURE.md#not-neutral-yet), with the stage that removes it.
37. **A container a plugin starts beside the sandbox is tied to its run's session** (`register_container`, `start_process`). The sandbox service removes it once the session ends (SBX-13, SBX-14); the plugin has no removal of its own.

**The storage** (see [The storage port](../src/orchestration/spec/ARCHITECTURE.md#the-storage-port))

38. **A service reaches its state through the storage port alone, and assumes no local directory for it.** What the user has entered is state too: the settings the sandbox service's, the authentications the credentials service's, the logins the agent service's ([step 6.2](#step-62-what-the-user-has-entered-is-the-sandboxs)). What is no state (sockets, trees mounted into containers, short-lived credentials) [stays out of the port](../src/orchestration/spec/ARCHITECTURE.md#what-stays-out-of-the-port), and each such file is listed there with the stage that takes it (STO-01, STO-14).
39. **The storage port's terms name no file system.** Paths, modes, renames and locks are known to its file backend alone (layer 1); an item is named by its collection and its key.
40. **A driver and the driver interface keep no state of their own.** What they keep is a record of the sandbox service (SBX-17), its content theirs to understand.

**The network** (see [The service interface](#the-service-interface))

41. **A service is found by its name and nothing else.** Its address comes from `CLAUDE_SANDBOX_SERVICES` or its manifest, and only the service interface looks it up (SVC-71, SVC-84). No caller names a port, a path or a socket of a service, and none assumes that it is on the same machine.
42. **A caller is its key, never its address or its network.** A driver has one too, and run.sh gets it from the Docker broker, which knows the user by the kernel's word (SEC-125). Networks decide only who can reach a service (SEC-103).
43. **No process ID crosses from one component to another.** A run, a session and an executor are known by their ID, and live while they hold a connection open (SVC-76, SBX-27, JOB-05, SVC-82) and their container runs (SBX-34). Within one process tree its own supervisor may look for its descendants and signal them: that ID never leaves the tree ([jobs](../src/interfaces/driver/spec/ARCHITECTURE.md#jobs-and-their-executors)).
44. **The service key is the services' and root's program's alone.** Everyone else is handed a token, or, a driver and the stack's executor, reads its own (SEC-101, SEC-124).

**Containers** (see [the stack](#the-stack) and [the runs' networks](#the-runs-networks))

45. **No host path, unix socket, published port or process ID crosses a container's boundary.** A container gets files as a volume or a secret of the runtime port, reaches a service over a network with its own key, and is known by its name (SVC-88, RTM-19). The exceptions are the stack's alone, and root's compose file and program make them: the broker's socket in the sandbox service's container and no other (SEC-111), what root's program mounts of the stack's volume and of its own directory (SEC-109, SEC-124), and the few ports of STK-10. Nothing of the user's home is in any container (USR-01).
46. **One network, one kind of client.** Who may reach a service is decided by the networks its container is on: a run's own, its agent's, one for each container beside it ([networks](#the-runs-networks)). No container of a run shares a network with another run's (NET-05).
47. **Nobody opens the user's own files** but install.sh, `run.sh`'s export and import and the migration script, each those that USR-01 names. What the user has entered the services keep: a run gets what it needs of it in its plan, a service by a job of the stack's executor, a driver from the sandbox and the credentials service (USR-02..USR-05, USR-19); the stack's executor alone is handed it as it is kept (SEC-147).
48. **A token proves, it never travels.** Client and service each prove that they hold it in a TLS 1.3 handshake, and everything after it is encrypted (SEC-97, SEC-104), on every network, loopback included.
49. **What the sandbox keeps is in the stack's volume, its keys in root's directory, and nothing of either in the user's home** (STK-21, STK-29).

## Layers

```
 implementations (outside the layers), each on layer 5 alone:
   the driver behind run.sh, a thin client on the host  ·  the web UI's, in a container behind the web server
   one in a container that does what the orchestrators' tools ask, and the events' triggers  ·  the sweep's container
                               │ a driver uses L5 only
                               ▼
 ╔═══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L5  DRIVER INTERFACE        src/interfaces/driver/{host,container}                 composition root           ║
 ║     config: system · groups · roles · projects · scopes → resolved settings                                   ║
 ║     (kept by the sandbox service, the authentications by the credentials service; asked for in a job alone)   ║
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
 ║                 networks and image · the settings and the runs' records, for the driver interface             ║
 ║   agent         plugins say, the agent gets (auth provided, home handed) · per-run home copies · each agent's   ║
 ║                 login (AGS-08) · the agents' sign-in, suggestions, models and forget-run hooks                ║
 ║   credentials   put · remove · timed mints as jobs · token providers as jobs, cached · /run/credentials (ro)  ║
 ║                 · the authentications with their files · the sandbox's own identity at Google                 ║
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
| something a service keeps | a collection of its namespace, of the shape that fits: a record, a log or a blob ([the storage port](../src/orchestration/spec/ARCHITECTURE.md#the-storage-port)); never a file it opens itself |
| a new operation on kept state | the storage port (`src/orchestration/host/storage.py`), in neutral terms, its guarantee and its case in the contract test (STO-13); its file side in the file backend |
| another storage backend (a database, an object store) | a module beside the file backend in layer 1 (`src/storage/`), held to the contract test; no caller changes |
| something a driver or the driver interface keeps | a record of the sandbox service (SBX-17), through the service client |
| a program that starts plugin or agent code, for whomever | a kind of job of the driver interface's, and an op of the service whose it is ([jobs](../src/interfaces/driver/spec/ARCHITECTURE.md#jobs-and-their-executors)); never a process of a driver's or a service's |
| a new caller of a service | an identity of the wire (SVC-25), its token handed to it; the ops it may call declare it |
| something that must know whether a run or a session lives | the service it is open on, or `data.runs()`; for a container, `workload.watch`; never a process ID |
| a file a container is handed | a secret or a volume of the runtime port, named by the service whose it is ([volumes and secrets](../src/orchestration/spec/ARCHITECTURE.md#volumes-and-secrets-on-docker)); never a path |
| something a container has to reach | an op of a service on that container's network, or a tunnel (SVC-87); never a socket or a published port |
| something a service needs of what another keeps for the user (a setting, an authentication, a login) | a job of the stack's executor: the worker [`watch`](../src/interfaces/driver/spec/ARCHITECTURE.md#the-worker-watch), or a job that asks for it itself (USR-04); never a call of the other service |
| something a driver shows or saves of the settings or the authentications | [the worker `settings`](../src/interfaces/driver/spec/ARCHITECTURE.md#the-settings-worker), asked for with the op of that name of the service that keeps it (USR-19); never a file the driver opens |
| something more that the user enters | a collection of the service whose it is, saved through the worker `settings`, and in the export and the import (CFG-31); never a file in the home (USR-01) |
| something the user says about the stack itself (where the web UI is published, say) | a flag of install.sh and an option of `stack.up` that root's program checks (STK-28, SEC-122) |
| a driver that keeps running | a container in its manifest's `containers` (CMP-14, STK-30), with the `networks` it is on, and the version of the compose file's template; the web pages: the web server's image, never the drivers' |
| a host program a plugin or an agent needs | a Debian package in its manifest's `hostPackages`, which the runs' image gets (STK-38) |
| something of the host's that a plugin's hook reads, as the certificates added to it are | an option of the stack that install.sh hands over, and a key of the manifest (`hostCertificates`) by which the run's plan carries it (STK-37, USR-03); never a path of the host |
| an agent's login | the agent service's collection `logins`, given to that agent's own code alone (AGS-08); where its program has it in a container, the manifest's `login` says ([an agent's login](../src/interfaces/agent/spec/ARCHITECTURE.md#an-agents-login)) |
| what a hook has to know of the host: a device, its name | `runtime.info` (RTM-05); `SANDBOX_HOST_NAME` of the plan (USR-10); never a look at the host itself |
| a program of a plugin's that outlives its hook | `run.start_process`: a container of its own (SBX-38) |
| a service's container, its mounts or networks | the compose file's template ([the stack](#the-stack)), and its version |
| something a plugin needs of its run's sandbox (a new `pass_*`) | an op of the sandbox service, for a run's plugins and agent |
| something a plugin needs of other containers or images | the sandbox service's `runtime` op; a container beside the sandbox: `register_container` |
| building, starting or ending a sandbox | the sandbox service |
| something every service needs (an error kind, a caller, a job kind's handling) | the service interface (`src/services/interface`) |
| an op's typed wrapper, or a helper that calls one | the service client (`src/interfaces/service`) |
| a name or a limit both a service and its callers check | the service, in layer 3; the service client imports it |
| what an orchestrator's tool does, or an event's delivery | the driver that takes the delegation service's requests; a tool's arguments and their shape: the delegation service |
| something several plugins or agents need (credential, proxy, agent word, kept state) | an op of the service that owns it, or a new service under `src/services/<name>/{host,container}` on the service interface, with its `service.json` |
| a file a plugin or an agent keeps on the host | an op of the service that owns it (credentials, plugin data, agent), never a write of its own (rule 34) |
| a new stage or manifest key | the plugin or agent interface |
| what a run is, or its configuration | the driver interface |
| a new kind of job | the driver interface's jobs (rule 35), listed under [Jobs](../src/interfaces/driver/spec/ARCHITECTURE.md#jobs-and-their-executors) |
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
   the drivers' containers, by their manifests: the web UI's (the pages at its published port, before it a sign-in where one is asked for), the one
   that does what orchestrators ask · sweep; those that reach the services with the driver's token
   jobs                                                                              the stack's executor: what runs without a run, and each run's plan
   │ sandbox alone has the broker's socket, and starts for each run, on the run's networks:
   ▼
 ═══ containers of a run (not in the compose file: a service's re-creation ends none) ═══════════════════════════
   the run's container         holder, and under it the run's process               image claude-sandbox-runs
   its executor's container    the run's job, mints, providers, page commands        image claude-sandbox-runs
   a plugin's process          a broker of its own, say                             image claude-sandbox-runs
   the agent's container       sandbox-<RUN_ID>                                      image claude-agent:…
   containers beside it        a demo · an editor                                   theirs
```

No systemd unit is the user's any more: no user unit, no timer, no lingering (INST-158). The sweep's container sweeps once an hour and as `run.sh --sweep-runs` asks (`sweep_deleted_runs`: for each project a kept run
names, poll's refresh; each kept run with no open item on its branch and no kept child forgotten on every service; a project whose refresh failed skipped). A client never starts a service (SVC-08).

**One step.** The sandbox service is the one service that starts processes for a run: in a container it can start none on the host. So it, the holders, the runs' processes, their executors and the networks all of these
meet on moved together, in the second step of part 4.3b2: a run's container could not have reached a sandbox service that listens on the host's loopback, nor would a service in a container have found an executor to start.

<a id="the-stack"></a>
### The stack

One compose project, `claude-sandbox`, from `/etc/claude-sandbox/compose.yml` (root's, 0644), which install-host.sh renders
from its template (`src/broker/compose.yml`, beside root's `stack.py`) and the `containers`, `networks` and `published` of the drivers' manifests (CMP-14) for the one user whom the broker serves.
`SANDBOX_COMPOSE_DIR` has install-host.sh write it to another directory, for the installers' tests alone: neither the broker nor `stack.py` goes by it (SEC-108).

The template has a line of its own, `x-claude-sandbox-version: <integer>`, which the rendered file keeps: its version, 11 with stage 6, raised with each change of
the template or of what a driver's manifest declares there (STK-09); `tests/unit/test_architecture.py` holds each container of the rendered file to a list of keys and values, so that whatever is not listed fails (STK-14). The file's containers are keyed by their names of SVC-71 (`agent`, `plugin-data`, …), those of the drivers' manifests (STK-30), `sweep` and `jobs`, each runs [the image of its trust boundary](#the-sandboxs-images), and all
are on its network `services`; but `web-server` and `sign-in` run images of their own and are on none but the web UI's networks. What the user may say about it, [the options](#the-stacks-options), root's program writes into a second file beside it, `/run/claude-sandbox-stack/options.yml`.

| | |
|---|---|
| **Starts** | `claude-sandbox-stack.service` (`Type=oneshot`, `RemainAfterExit`) runs root's own copy, `python3 -I <broker dir>/stack.py up` (`/usr/local/lib/claude-sandbox`), once Docker runs, at each boot, without a login (lab/035). It needs Docker's compose plugin, which install-host.sh installs where it is missing (the package `docker-compose-plugin`, INST-08, INST-11). `restart: unless-stopped` brings back one that crashed |
| **Restart and update without the `docker` group** | `./install.sh` takes the images' digests from the archive it was unpacked with (STK-05), or in a clone builds the images through the broker as the user (STK-39), then asks the broker for `stack.up`; `stack.restart` makes one container anew. Both run root's `stack.py` on root's file and take a container's name and [the stack's options](#the-stacks-options) at most (SEC-108), on a socket of their own that no container has (SEC-123) |
| **A change of the stack itself** (a service, a mount, a network) | needs `sudo ./install-host.sh --user NAME` again: `./install.sh` compares the template's version with `stack.status` and says so (STK-09) |
| **Image** | [three of the sandbox's own](#the-sandboxs-images) (STK-38): the services run `claude-sandbox-services`; the stack's executor (`jobs`) and a run's own containers `claude-sandbox-runs`; the drivers and the sweep `claude-sandbox-drivers`. Nothing mounts the checkout, so an edit takes effect with the next `./install.sh` (STK-07). The web server's is another, `claude-sandbox-web-server`, and the sign-in's is oauth2-proxy's official one, named by its digest in its driver's manifest. What the machine does not have of the images that a digest is given of, and the sign-in's, `stack.py` fetches in `stack.up` before anything changes, never at a boot or a restart |
| **Order** | the other services `depends_on` the sandbox service's container: whenever the stack is brought up it starts first, so that it can connect the others to the open runs' networks (NET-06) well within the 90 s they keep a run that nobody holds (SVC-37). The stack's unit comes after `claude-sandbox-broker.socket`, whose directory the sandbox service has mounted |
| **What makes a container anew** (STK-06) | its image's ID, its definition, or one of the two labels `stack.py` fills in: the log level that the environment file asks for (`claude-sandbox.log`, SVC-07), and a digest of what the container has mounted, each secret's digest and each directory's or file's inode (`claude-sandbox.mounted`). Compose compares them with those the container was made with. So a new service key or a replaced directory takes effect with the next `up` whichever attempt mounted it, also after one that failed or a `restart` between; the digest gives nothing of the key away. And a container that was down as a network of its went, a run's that is over, could never start again, since Docker looks for the network: `up` looks for such and has Compose make them anew |
| **Ready** | each container has a health check of its own, which `stack.status` hands on: a service pings itself, a driver and the stack's executor say whether they are connected to every service they use. `web-server`'s asks itself for `/`. The sign-in's image has no program for a check, so root's `stack.py` asks its published port for `/ping`. install.sh waits for it (STK-06), since it reaches one service's port alone |
| **Which container is which service's** | for root's program Docker Compose's labels and the container's name; for the sandbox service the label `claude-sandbox.service: <name>`, by which it finds and watches them (NET-06). [Nobody else's container has any of them](../src/broker/spec/ARCHITECTURE.md#whose-a-container-is) (SEC-119, SEC-121) |
| **Each container** | the user's uid and gid, no capability, `no-new-privileges`, a read-only root file system with a `/tmp`, an init process (SEC-110); from the sandbox's own images `HOME` is `/home/sandbox`, and root hands each an `/etc/passwd` and the host's certificate authorities (STK-40, STK-16); `ip_forward=0` and `rp_filter=1` (SEC-107) |
| **Network** | `services`: an outbound network with the services of the stack alone, its subnet inside the range of the runs' networks (INST-144), with a way out, on which the drivers and the stack's executor reach the services too. The sandbox service's port alone is published, on `127.0.0.1`, for run.sh (STK-10). A driver's own networks are in its manifest: the web UI's. The runs' networks are connected later, by the sandbox service. The credential proxy's container, the stack's executor's and the web UI's sign-in's have the name `host.docker.internal` for the host (NET-09). A driver's container on a network of its own, which passes requests on by a container's name, has Docker's option `ndots:0`: a name that nobody has then leads nowhere |
| **Diagnostics** | the journal: `sudo journalctl -t claude-sandbox-<name>` (STK-11); a run's own containers log [into Docker's own files](../src/broker/spec/ARCHITECTURE.md#the-containers-log). The web server writes no line for a request, and its errors at `crit` alone, since the others hold the request's whole address (SEC-87) |

| Container | Of [the stack's volume](#the-stacks-volume), at its place in `/home/sandbox` | Else |
|---|---|---|
| each from the sandbox's own images | below | read-only: `/etc/passwd`; the certificate authorities, at `/etc/ssl/certs/ca-certificates.crt`, unless the host has none |
| each service's | below | read-only: the service key |
| sandbox | `sessions/`, `runs/`, `volumes/` and `agent/homes/` of the state; the mirrors; the projects' data and plugins' volumes | read-only `/run/claude-sandbox`, the directory of the broker's socket and not the socket, which is another file after the socket unit's restart |
| agent, credentials, plugin-data, credproxy, delegation | its own directory of the state | |
| poll | nothing | |
| web, orchestrator, sweep | nothing | read-only: the driver's token, the environment file |
| web-server | nothing | nothing |
| sign-in | nothing | read-only: its settings with its secrets, the certificate authorities; in its environment the proxy variables |
| jobs | nothing | read-only: its token, at `/run/stack/executor.token`, the environment file, at `/run/stack/environment`, and the certificates that were added to the host by hand, at `/run/stack/certificates` (STK-37) |

The compose file names no path of the user's, and none of the volume's. A container could leave a link in place of a directory that it has of the volume, and Docker,
as root, would follow it. So `stack.py` opens each source as the broker opens a mount's (no link on the way, SEC-109), bind-mounts what it opened under
`/run/claude-sandbox-stack/`, and the file names those places, with `create_host_path: false`. `/run/claude-sandbox` alone is named as it is: it is root's, and `stack.py` checks that it is and that nobody else can write on the way to it.
A directory of the volume that is missing `stack.py` makes, as NAME's (0700). After a boot, Docker's own restart of the containers therefore fails until the unit has run;
the unit then starts them.

<a id="the-stacks-volume"></a>
**The stack's volume** (STK-21, STK-22, SEC-128). One Docker volume, `claude-sandbox-<uid>`, made by `stack.py` with the owner's label and never named to Compose, so that no command of Compose's can remove it. In it, NAME's own (0700):

| In the volume | In the containers that have of it, at | Holds |
|---|---|---|
| `state/` | `~/.local/state/claude-sandbox` | [what each service keeps](../src/orchestration/spec/ARCHITECTURE.md#what-each-service-keeps), the home copies, the runs' secrets, the volumes' labels |
| `workspaces/` | `~/.agent-workspaces` | the mirrors of `/workspace` |
| `data/` | `~/.local/share/claude-sandbox` | the projects' data (`/data`), the plugins' volumes |

`~` is the containers' home here, `/home/sandbox` (STK-40). Below it the paths are those the code always had, so the file backend, the Docker adapter and the services stay as they are; only who opens a mount's source for Docker (`stack.py`, the broker) looks in the volume, at the place
`docker volume inspect` gives. The user cannot open it on the host: nobody but root puts a file into a project's `/data` or takes one out, and none is meant to. A backup of the home no longer has the sandbox's state. As root, `docker volume inspect -f '{{.Mountpoint}}' claude-sandbox-<uid>`
says where it lies. A later backend of the storage port (a database) takes `state/` over without any of this.

<a id="the-stacks-options"></a>
**The stack's options** (STK-28, SEC-122). All that install.sh may say about the stack, seven options, handed over together with `stack.up` as JSON. `stack.py` checks each and keeps them in `/var/lib/claude-sandbox/<uid>/options.json`, so that a boot brings up the same:

| Option | From | Becomes |
|---|---|---|
| `without`: names of drivers | `--skip` | that driver's containers are not in the project, and one that is there is removed |
| one called after the driver that is published (`published` in its manifest): `{address, port, names, demo_ports}` or `{sign_in: {…}}` | that driver's flags, as its manifest maps them | the published ports, of its published container or of its sign-in; the arguments of the one that is told how it is reached; the sign-in's settings, networks and that it is there at all |
| `certificates`: `{path: base64}`, 512 KiB at most | each file below the host's `/usr/local/share/ca-certificates`, by its path there (STK-37) | the directory `certificates`, which the stack's executor has mounted, for the plans of the runs that ask for them. One in which something changed is another directory, so that the container is made anew |
| `environment`: the environment file's text | INST-88 | the secret `environment` |
| `images`: `{image: digest}` | `images.json` of the archive (CI-49); none in a clone, whose images were built here | each image, fetched by its digest where the machine does not have it, from the one registry that the template names (`x-claude-sandbox-registry`), and then given its name, by which the compose file, the sandbox service and the broker have it (STK-05). An image that is none of the stack's, or what is no digest, is refused |
| `authorities`: a bundle, 4 MiB at most | the host's system store as install.sh runs, the first there is of `/etc/ssl/certs/ca-certificates.crt`, `/etc/pki/tls/certs/ca-bundle.crt`, `/etc/ssl/ca-bundle.pem`, `/etc/ssl/cert.pem`; empty where it has none (STK-16) | the file `authorities.crt`, mounted in place of Debian's bundle; an empty one is not mounted, and Debian's holds. The sign-in's authorities too |
| `flags`: `[[flag, value]]` | the flags of this `./install.sh` that hold for as long as they are given, `--skip` among them, as they were typed (INST-161) | nothing of the stack. `stack.status` gives them back to the next `./install.sh`, and the driver that is published is started with them, for the update command that it shows. Each is a name and one line of text: a file's path, a variable's name, never what the file holds or the secret. No other container has them, a run's and an agent's least of all |

**An address that is not there at a boot** (STK-31): `up` leaves the web server out and notes it; the broker, which runs as long as the sandbox service is connected to it, looks every 20 s and, once the address is there, has that one container started and no other touched. While install-host.sh has the stack's containers out of the way (INST-151) it starts nothing.

The options go over a socket of their own, `/run/claude-sandbox-host/stack.sock`, which no container has: with the operations of the stack on the broker's socket, whoever took over the sandbox service could have a port published or everything that the user has entered exported (SEC-123).

<a id="the-stacks-secrets"></a>
**The stack's secrets** (STK-29, SEC-124). `/var/lib/claude-sandbox/<uid>` is root's, 0700; each file in it is NAME's to read (0400), so that a container of NAME's uid can read what is mounted into it and nobody of the host can get at it but root.

| File | In the container of |
|---|---|
| `service.key`, made by root's program | each service |
| `driver.token`, made from it | web, orchestrator, sweep; run.sh by `stack.token` |
| `executor.token`, made from it | jobs |
| `certificates/`, of the option: no secret, but kept as these are | jobs |
| `passwd`, which `stack.py` writes: NAME's uid and gid as the user `sandbox`; `authorities.crt`, of the option. No secrets, but kept as these are | each from the sandbox's own images, a run's own among them, which the broker hands them to |
| `environment`, install.sh's | web, orchestrator, sweep, jobs |
| `sign-in/`: oauth2-proxy's settings file, which `stack.py` writes from the options, the client's three values in it; the TLS certificate and key; the certificate authorities, those of the option `authorities` | sign-in |

**One user of a machine** (STK-18). Before 4.3a a second user could move the ports by hand (`CLAUDE_SANDBOX_SERVICES`) and use the `docker` group. Now root's part is there once: the ports
of the manifests, the broker's socket and units, `/etc/claude-sandbox/compose.yml`, the project `claude-sandbox`, `/run/claude-sandbox-stack`, the services' block of addresses (the last of the range),
the journal's identifiers and the images' names, each of which leads to one image at a time, though an image holds nothing of any user (STK-40). Ports made from the uid would lift one of these alone, so that was not done:
of the ports only the sandbox service's and the web UI's are left with stage 5, and each of the others needs the user's name or uid in it before two can share a machine. The user decided that this is no part of stage 5. The volume and the secrets have the uid in their names, so that a second NAME does not find the first one's.

<a id="what-a-drivers-container-can-reach"></a>
**What the containers of the drivers and of the stack's executor can reach** (SEC-124, SEC-126, SEC-129, SEC-147). None has the service key, the broker's socket or anything of the stack's volume.

| | web, orchestrator, sweep | jobs |
|---|---|---|
| who can connect to it | the web UI's: the web server alone. The other two listen nowhere | nobody: it listens nowhere |
| holds | the driver's token, the environment file | its own token, the environment file, the certificates added to the host |
| so whoever took it over could | do all that a driver may at every service: start and end runs, read their conversations, change settings, and so have a run use every authentication. Read no secret's value (SEC-126) | read the settings, the authentications with their secrets and signed tokens, and the logins; answer the services' jobs falsely, the check of what is saved among them. Start no run, and read no run's plan or conversation but those plans it works out |
| whose code runs in it | the sandbox's own | plugin and agent code without a run too (the polling sources): a boundary towards the host, the service key and the driver's token, none towards the settings, the authentications and the logins (SVC-33) |

**The web server's and the sign-in's containers** hold less still. The web server has the pages, which are the same for everybody, and no secret: whoever took it over could change what the browser is shown, and so act as whoever has the web UI open. The sign-in has its own secrets: whoever took it over could let
anybody through to the web UI. Neither reaches a service, a run or the stack's volume.

<a id="the-sandboxs-images"></a>
### The sandbox's images

`claude-sandbox-services`, `claude-sandbox-runs` and `claude-sandbox-drivers`, [one for each trust boundary](#one-image-for-each-trust-boundary) (STK-38), are three targets of one recipe, `src/orchestration/host/images.Dockerfile`: Debian trixie, pinned by digest,
with every package in its newest version. CI builds and pushes them, and the machine fetches them by digest (STK-05); in a clone install.sh builds them, by the same code, through the runtime port (STK-39, lab/021). `image.build` takes a context directory with its own
Dockerfile, so `stack.py` of the runtime port lays one out for each image: the recipe, what the image holds of the checkout, `pyproject.toml` with `uv.lock`, the commit and the host's certificates.

| In it | Where, and why |
|---|---|
| the checkout's code | `/opt/claude-sandbox`, whatever the checkout's own place is: what the programs of the image's containers use, worked out from the code (`contents.py`, by `image-contents.json` beside it; STK-41). The commit it was built from is beside it, `/opt/claude-sandbox.commit`: a daemon reads the version it logs (LOG-20) from `<code>.commit`, `<code>` being the directory its code lies in. A daemon that a test runs from a checkout has no such file beside it and asks git |
| beside that code | services: as data, all that the agent's image is built from, since the sandbox service builds that one from here (`Dockerfile`, `src/`, `agents/`, `plugins/`), so that the digest of what it is built from (INST-134) is the checkout's. Runs: `plugins/` and `agents/`, whose code runs there. Drivers: the plugins' and agents' manifests alone |
| the Python environment | `/opt/venv`, Python 3.13 with the packages of the image's own group of `uv.lock` (`services`, `runs`, `drivers`), never the checkout's `.venv` (lab/022). That one, on the host, has what run.sh and the installers run and nothing else: `google-auth` and `requests`, the `dependencies` of `pyproject.toml` |
| **no web pages** | nor `web/`, Node or oauth2-proxy: the pages are in the web server's image |
| programs | `python3` and `ca-certificates`; services: `jq`; runs: `jq`, `git` and every manifest's `hostPackages`. `PATH` includes `/usr/sbin`, where Debian has openconnect |
| **no agent's program** | An agent's CLI is not the sandbox's to pass on, and these images are pushed to a registry that may be public (STK-33). CI looks into each before it pushes it (CI-43). [An agent's sign-in](../src/services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) runs in a container of that agent's own image instead |
| nobody's user | `sandbox`, uid and gid 1000. Each container runs with NAME's uid and gid and is handed an `/etc/passwd` of root's in which these are `sandbox`'s (STK-40): ssh starts for no uid without an entry (lab/021) |
| the home directory | `/home/sandbox`, empty, root's, open to every uid to pass through; what lies in it is mounted. A service's state directory, on the way to its mounts, is a `tmpfs` of NAME's own that nobody writes to (0500): the services refuse one that is not the user's (SVC-11, SEC-94) |
| **no certificates of a host's** | Debian's bundle, `/etc/ssl/certs/ca-certificates.crt`, which `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` name; [the host's](#the-stacks-options) are mounted in its place as the container starts (STK-16). A run's own such variables do not count (USR-16, USR-18). In a build in a clone the steps that fetch something have the host's mounted for themselves alone (STK-39) |

The commands of a run's containers name programs of the image, never of the checkout a driver runs from: `runs.command()` is
`/opt/venv/bin/python /opt/claude-sandbox/src/interfaces/driver/host/__main__.py`, and the executor's command likewise, which the run's process names from there. A driver of another
version than the image is one whose checkout was edited since the last `./install.sh`; each op's args say where the two do not fit (SVC-49).

## The service interface

<a id="the-runs-networks"></a>
### The runs' networks

```mermaid
flowchart LR
  host["host: run.sh, the browser"]
  subgraph stack["services (network services)"]
    five["sandbox · agent · credentials · plugin-data · poll"]
    two["credproxy · delegation"]
    drv["the other drivers · sweep · jobs"]
    web["the web UI server"]
  end
  subgraph webui["the web UI's front"]
    ws["the web server"]
    si["a sign-in"]
  end
  subgraph run["run R"]
    own["run's container"]
    job["its executor's container"]
    proc["a plugin's process"]
    agent["agent's container"]
    demo["demo"]
    vsc["an editor"]
  end
  net(("internet"))
  host -- "127.0.0.1:17810, sandbox alone" --> five
  host -- "the published port, without a sign-in" --> ws
  host -. "the published port, with it" .-> si
  si -.-> ws
  ws --> web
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
| `services`, with the sandbox service's port on `127.0.0.1` | outbound | the seven services, the drivers, the stack's executor; run.sh comes in by the port | any local user, who takes that port of `127.0.0.1` while the container is made anew; any local user can connect | nothing: without the key no handshake completes, and what is passed on stays encrypted (SEC-104) |
| the drivers' own, by their manifests | as the manifest says | the containers that the manifest puts there (the web UI's) | | |
| `R-own` | isolated | the run's container, its executor's, its plugins' processes, every service | the executor's and the plugins' containers, whose code is the user's plugins: with raw packets they can draw the traffic of the run's container, whose key is the driver's, to themselves | nothing, for the same reason. Before stage 4's handshake it would have been the driver's token |
| `R-agent` | isolated | the agent's container, credproxy, delegation where the run orchestrates, the plugins' processes that serve it | **the agent**, root in its container when it wants: it can pose as credproxy or delegation, or as the plugin's process, to the others there | nothing of a service: only `container@R`'s own connections run there, whose key the agent has anyway. The plugin's process reaches the services over `R-own` |
| `R-<n>`, one for each container beside the sandbox | isolated | that container; credproxy where it takes routes; the web UI's where it is `served` | the container itself | the container's own key alone; of the web UI nothing: its server takes no connection there, and what it sends is a request for that very container, with that one's secret where it has one. |
| the sign-in's, of no run | outbound | [an agent's sign-in's container](../src/services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) | any local user can connect, and nothing listens there | nothing |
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
  through the stack's executor was weighed and not taken: it would open the host's loopback to a container. A job without a run does not reach it either, being in the stack's executor's container (USR-25); `./install.sh` alone is on the host.
- **Cost of a start**: at most 7 networks and about 10 connects, 1.5 to 2 s one after another by lab/031's figures (0.06 s and 0.15 s each),
  less where they are made side by side.

<a id="stage-6"></a>
<a id="what-stage-5-leaves-to-stage-6"></a>
### Stage 6: components on their own, the user's files in the sandbox, images from the registry

Three pull requests, with their requirements in [REQUIREMENTS.md](REQUIREMENTS.md#stage-6-of-the-restructuring-in-three-steps): 6.1, then 6.2, and after it 6.3. All three are built: the compose file's template is at version 11 (6.2 took 10, 6.3 took 11), and nothing of the sandbox is tied to the host but
root's layer 1 (Docker, Sysbox, the broker, the compose file, the stack's unit) and `run.sh`. Each part of the documents lies where [the move](#the-move) of 6.1 put it.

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
**The move.** The documents were cleared first, where they lay; then one commit moved them and reworded nothing. The history has the scripts and the list by which it was made. 1944 requirements under 165 headings: 119 headings went whole, 46 were divided; 442 requirements stayed at the root, 1502 went to 38 components.

Each component has its own `spec/REQUIREMENTS.md` and `spec/SECURITY.md` with one line that says whose they are, and below it each heading that something of the component's stands under, **at the level and in the words it had, with the headings above it**, so that every heading path and every anchor stayed.
Which file has a requirement now, `spec/check.py --where ID` says (CMP-05). A component of which there is nothing to say alone has no `spec/`: `src/common`, whose rules hold for every program (Logging).

By which rule a requirement has its place, for what comes later too:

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
| the document's beginning; Installation and running, its Host prerequisites, install-host.sh, install.sh, The migration script, Drivers, Systemd units, The host services' environment, Docker's build cache | root: installers and stack serve all | INST-76: `drivers/cli`; INST-29, INST-30, INST-102, INST-109, INST-157, INST-164: `drivers/web` |
| › Sessions | `drivers/cli` | INST-02, INST-05, INST-141, INST-142, INST-147, INST-148: sandbox service; INST-04: `web` |
| › Image build | sandbox service | INST-38, INST-47, INST-131: `project-setup` |
| Configuration › Project file | `src/interfaces/driver` | CFG-16: `git-workspace`; CFG-29: sandbox service; CFG-30..CFG-33: root (run.sh, the broker and two services) |
| › Plugin access to configuration | `src/interfaces/plugin` | |
| Authentications › The authentication file | credentials service | what the page shows and takes: `web`; AUTH-08, AUTH-26, AUTH-27: `src/interfaces/driver` |
| › Authentication types, › Authentication settings | `src/interfaces/driver` | |
| Settings, but Mounts and ownership (`src/orchestration`) | `src/interfaces/driver` | what is one agent's: that agent; SET-70: `src/interfaces/agent`; SET-16, SET-20..SET-22, SET-38, SET-39: `git-workspace`; SET-19, SET-65: `token-auth`; SET-32, SET-34, SET-40: `drivers/web`; SET-33: `src/interfaces/plugin` |
| Web UI, all but the next two | `web` | "the web UI server shall", the web server (WEB-336, WEB-340..WEB-342) and WEB-21: `drivers/web`; WEB-126, now under Plugins › git-workspace: that plugin |
| › Google sign-in | `drivers/web`, whose container it is | |
| › VS Code | `vs-code` | |
| Agents, › The agent interface; › claude, › copilot, › deepseek | `src/interfaces/agent`; the agent named | |
| Workspace mirror | sandbox service | MIR-07, MIR-09, MIR-12, MIR-13: `drivers/web` |
| Services: its beginning, the stage 6 table, The services' containers, Files belong to their service | root | STK-08, STK-18: `src/broker`; the drivers' containers, STK-32, STK-34..STK-36, STK-42, STK-44: `drivers/web`; STK-43: `drivers/orchestrator` |
| › Service daemons, › The service interface's wire, › Callers | `src/services/interface` | |
| › Runs | `src/services/interface` | the kept runs and what a run's process does (SVC-53..SVC-60, SVC-62, SVC-65, SVC-66, SVC-69, SVC-70, SVC-76, SVC-78): `src/interfaces/driver`; SVC-61: `drivers/cli` |
| › Jobs | `src/interfaces/driver` | SVC-41, SVC-45, SVC-46, JOB-06, JOB-07, JOB-10: `src/services/interface`; JOB-02, JOB-12, JOB-14: sandbox service |
| › The client half | `src/interfaces/service` | SVC-68, SVC-82..SVC-84, SVC-88: root |
| › A run's plan and what the user has entered | `src/interfaces/driver` | USR-01, USR-25: root; USR-13: sandbox service; USR-23: agent service |
| › The runs' networks | sandbox service | NET-05, NET-09: root; NET-10, NET-11: `drivers/web` |
| › the six services with a heading of their own; Polling service | each its service | |
| Runtime port, Storage port | `src/orchestration` | RTM-06, STO-14: root; STO-12: `src/storage` |
| Plugins › Enabling plugins, › The plugin interface with its three | `src/interfaces/plugin` | PLG-05: root, a list; PLG-32: `drivers/web` |
| Plugins › each plugin | that plugin | orchestrator › Delegation service: that service; › Example roles: root (`examples/`) |
| Logging; The requirements' formal model; Components; Tests in CI | root | LOG-07: `web`; LOG-23: `gcp-vm` |

| Section of SECURITY.md | To | But |
|---|---|---|
| Security model; the installers' four; The authentication file (the export, what is documented); Logging; Tests in CI | root | SEC-140, SEC-141 (the signing key): credentials service; in the security model what is one plugin's (SEC-04; SEC-18..SEC-20): `git-workspace`, `data-mounts` |
| Authentication types | credentials service | AUTH-13: `web` |
| Settings › Sandbox and agent settings; Agents; Plugins | the agent or plugin named | orchestrator: ORC-111, ORC-283: `drivers/orchestrator`; ORC-190..ORC-192, ORC-302, SEC-59: delegation service |
| Web UI › Installation and launch, › Development server; › Network exposure, › Google sign-in, › Roles, › Demo servers; › VS Code | `web`; `drivers/web`; `vs-code` | |
| Services › Service daemons, › wire, › Callers | `src/services/interface` | SEC-96, SEC-99, SEC-101, SEC-103, SEC-104, SEC-124, SEC-125: root; SEC-98, SEC-100: `src/interfaces/service`; SEC-116, SEC-117: sandbox service |
| › Jobs | `src/interfaces/driver` | SEC-81, SEC-126: root |
| › The services' containers; › The runs' networks | `src/broker`; root | SEC-110, SEC-111, SEC-128: root; SEC-107: sandbox service; SEC-143: `drivers/web` |
| › each service; Polling service; Runtime port; Storage port | that service; `src/broker`; `src/storage` | SEC-82: `gcp-vm`; SEC-92, SEC-95: `src/orchestration` |

| Section of ARCHITECTURE.md | To |
|---|---|
| Rules; Layers, Where new code goes, Host processes; The stack with its volume, options and secrets; The host image; The runs' networks; Stage 6; Migrations; How a run boots | root: they say how the parts stand together |
| Whose a container is; What the sandbox service can reach; Docker's own restart; The Docker broker | `src/broker` |
| Jobs and their executors, The worker `settings`, The driver interface, Settings with Declaring settings; from The sandbox service: A run's plan, A run without a session | `src/interfaces/driver` |
| The sandbox service, the rest; An agent's sign-in | sandbox service |
| The delegation service and the orchestrator driver | delegation service |
| The service interface | `src/services/interface` |
| The agent interface; `agent.py`; `userFiles` (gone with 6.2) | `src/interfaces/agent` |
| The plugin interface, `plugin.py`, The token interface, The provider interface, The project's view | `src/interfaces/plugin` |
| The credential proxy; The polling service; The web driver, with The web server's image and The web UI's containers | each its component |
| The runtime port; The storage port; What each service keeps; What stays out of the port | `src/orchestration` |
| Feature mechanics: each row | the component it names; Image build, Docker build cache, uid: root |
| What crossed into a container before stage 4; What stage 4 leaves to stage 5; Stage 5; and in REQUIREMENTS.md the tables of the five parts, of stage 4 and of stage 5 | nowhere: they are built, and went before the move, so that the move leaves nothing out; the history has them |

FORMAL_MODEL.md stays at the root whole, as the model check's description; its list of the models goes, since the check prints it. `spec/check.py` and its tests stay.

| Model | To | How |
|---|---|---|
| `dev-server`, `gcp-vm`, `upstream-proxy`; `chat-bridge` | their plugin; `agents/claude` | whole |
| `web-sessions`, `web-settings` | `web` | whole; each names the few sections of `drivers/web` too, on which it is built |
| `small-plugins` | `ca-certs`, `vpn`, `agent-status`, `data-mounts`, `virtualization` | divided |
| `workspace` | `git-workspace`, `vs-code`, `project-setup` | divided |
| `agents` | `src/interfaces/agent`, `agents/claude`, `agents/copilot`, `agents/deepseek` | divided; an agent's part knows that agent alone, and says of itself whether it has a sign-in and runs in a chat alone |
| `web-access` | `web`; `vs-code`, as `editor` | divided; `web`'s part names what it asks of `drivers/web` too, on which it is built |
| `orchestrator` | the orchestrator plugin | whole; it names what it asks of its driver and of the delegation service |
| `tokens` | `token-auth`, with the token interface's clauses; `github` | divided |
| `polling` | the mirror's part to the sandbox service and `drivers/web`; the rest stays at the root | divided |
| `installer`, `ci`, `security-model`, `example-roles` | root | whole: their sections are the root's |
| `sessions`, `image`, `configuration`, `agent-settings`, `authentications`, and `polling`'s rest | root | whole: each asks whether requirements of several components contradict each other, which no part of it could |

- **Divided** means: a clause, a mark or a waiver goes where its requirement goes, unchanged; with it go the declarations it uses, those that these use, and each constraint that speaks of variables among them alone, copied where two parts need one. A constraint that would bring another component's variables in stays out: so a part allows more situations than the whole did, and its check is the stricter. Where a part needs something of what another decides, it has a declaration of its own in the place of the whole's: what stops a run at its start is in each part its own reasons and one free `other-stop`; `github`'s part takes a token of the token interface as given or not. Every part above passes, with the same clauses in all as before. The polling service apart from the plugin interface does not: outcomes of its are decided by clauses of both.
- **Each entry of the exempt list** goes with its heading; one whose heading is divided goes with each part.
- **How the checks find their files afterwards**: by the tree, never by a list. The model check takes every folder `spec/` that Git tracks, or one component's; the trace check (CI-23) reads the requirements documents of each; the Mermaid check the models' READMEs of each; `test_architecture.py` has the component of a file from its path and its rules where they are, which CI reads too (CI-53).

| Part of README.md | To |
|---|---|
| what the project is; Quick start; what the host needs and what `install.sh` does; the volume; who can connect to what; The auto-merge's settings on GitHub; Release notes | root, without what is said of a plugin, an agent or a driver: it links to the three folders they lie in |
| the settings of a group, a role and a project in the Quick start's comments | `src/interfaces/driver` |
| run.sh's commands | `drivers/cli` |
| where the logs are of each service; what a run's containers are | the service or the root's part on the stack |
| `/data` and who can put a file there | `data-mounts` |

**Tests** go with what they test: `src/services/tests` and `src/interfaces/tests` are divided by the component whose requirement a test names, and what unit tests of several share lies in `tests/support/` and `tests/stubs/`, what acceptance tests share stays in the root's `tests/acceptance/` (CMP-12). The tests that need the real plugins, agents and drivers together go to `tests/real/`.

<a id="nobody-names-another"></a>
**Nobody names another** (CMP-07 to CMP-10). A deterministic check in place of the two there were (PLG-63, and the one on drivers in `test_architecture.py`), which both left out comments, tests, agents, documents and CI.
It has no list of what is still to do: nothing passes but the exceptions of CMP-10.

**The clearing.** Of the documents, before the move: some 240 requirements named another component, more than a quarter of them the root's and nearly half of them only because they cited the ID of a requirement that is to be another component's; 224 were reworded, 39 go to another component than was planned at first, and 16 new ones were split off. The rest of it is some 120 files of code, most in a comment alone, and some 335 of tests, nearly half of which took `claude` where a stand-in agent would do (both counted before stage 5 was through).

| How a requirement named another | Say | Cleared |
|---|---|---|
| it cites another's requirement | CI-26 cites GH-14 | what it needs of that is said, or the ID goes; whoever is built on the other may cite it, so the reference turns round |
| in an example in brackets | LOG-05, LOG-15, LOG-25 | "a plugin's process", "a plugin's log": the example goes to that plugin's document, where it is one |
| in a list of all | AGT-03, PLG-05, the table of AUTH-16 | the rule by the manifest at the root ("each directory under `agents/`", "a plugin whose manifest says that its settings enable it"); each row a requirement of its component |
| as the one that has a feature | SET-57, SET-77: claude and deepseek take a model, WEB-213 lists who shows it | "an agent whose manifest lists models"; that claude's does is claude's |
| it is wholly about one | SEC-18 to SEC-20 and DM-04, SEC-04, INST-29 | goes there with its ID |
| the stack and its drivers | STK-30, INST-90, SEC-124: "the web UI server, the orchestrator driver, the sweep" | "each container that a driver's manifest declares" (CMP-14) |

- **An ordinary word** (`github`, `permissions`) counts in quotes or backticks, but not with a component that has it as a setting's key of its own: `permissions` in token-auth's documents is a field of its tokens (CMP-09).
- **Tests** take a stand-in plugin, agent or driver out of `tests/stubs/`, whose manifest declares what the test is about. A test that needs the real one is that component's own, or lies in `tests/real/`.
- **The root's models are an exception**, and one that cannot be avoided: `configuration` or `agent-settings` asks whether requirements of several components contradict each other, and names them by their IDs. Nothing but headings and IDs is let through there.
- **No exception** for the root's README and the list of licences: the README links to `plugins/`, `agents/` and `drivers/`, where GitHub lists the folders and each has its own README, and the list of licences names packages, no component.
- **The web server's recipe and configuration** go to `drivers/web`, whose container it is: its manifest names the recipe, and the lower layer builds what a manifest names. A name that is an ordinary word too (`github`, `web`) says so in its manifest, so the check has no list.
- **The compose file's drivers** come from their manifests (CMP-14): `driver.json` gets `containers`. Root renders the file from the host's part it runs from, as it reads the manifests' flags today, gives each container that passes requests on by a container's name its `ndots:0` ([why](../drivers/web/spec/ARCHITECTURE.md#a-name-that-nobody-has)), and what may stand in the result is checked as ever (STK-14).

**Which tests run when** (CI-03, CI-05, CI-10, CI-52 to CI-55, CI-57):

| Event | Runs |
|---|---|
| a push to the default branch | no test and none of the checks beside the tests: only the images that have changed are built, looked into and pushed, then the archive |
| a push to another branch than the default one | the unit tests of the changed components; the checks of the architecture |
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
| this machine's settings, roles, project groups, projects | sandbox service | `settings` (`system`, `roles`, `group/<name>`, `project/<name>`): records | a driver, what it shows and saves (`settings`); the stack's executor (`entered`, `changes`) |
| the authentications; their files | credentials service | `authentications` (one record), `authentication-files` (entry, field): blobs; `file-notes` (one record): of each file its kind, its size and since when it is there, which a blob does not say | the stack's executor (`entered`, `changes`, `authentication`: one entry with its files and, to mint with, its signed token); a driver, with no secret (`settings`, SEC-126) |
| the signing key, the issuer, the provider registered with Google | credentials service | `signing` (one record): the keys, one or two, each with its number and when it was made | nobody (SEC-140); a driver, the public halves (`google`, by which it also registers the provider, makes the second key, goes over to it and starts the check) |
| an agent's login | agent service | `logins` (agent): a blob | the agent's own code, in a job (`agent_login`, `login_lock`, `agent_login_put`); the worker `watch`, by the agent's token, that it is another (`login_changes`) |

- **Only who reads changes.** The jobs `plan`, `settings` and `catalog` of the driver interface have the reading, the checks and the saving in one place each. They ask the two services in place of the file system: the service that is asked hands `settings` what it has and keeps what comes back; `plan` and `catalog` ask as `executor`. No service asks another. A run's plan holds what it held (USR-03), so plugins and agents see no difference.
- **What goes**: the container `user-executor` with its mounts and the option `mounts`; the jobs `user-tree`, `user-login` and `paths`; `hostFiles`, `userFiles`; `--mount`, `--project` and `--group` of install.sh; `SANDBOX_SETTINGS_DIR` and `PROJECT_CONFIG_FILE` as the user's variables. The worker `user-files` becomes `watch`: it follows both services' streams of changes, a token signed anew among them, and tells the service that asked.
- **Seven security requirements go with what they protected**: SEC-13, SEC-24, SET-07 and SET-11 (the copy of the agent's home), AGT-41 (the tokens left out of the copy of Copilot's), SEC-47 and AUTH-05 (the mode of the authentication file in the home). What the services keep in its place, SEC-93 keeps for the user alone.
- **An executor stays, and is not the user's**: `jobs`, the stack's executor. The polling sources, actions and status commands, the agents' suggestions, models, sign-ins and forget hooks are plugin and agent code that runs without a run, which no service and no driver may run (SEC-81). It has nothing mounted but its token, the environment file and the certificates. Its identity, `executor`, stays, and is a kind of caller of its own, `stack-executor`, apart from a run's executor: it alone may call the ops that hand out what the user has entered (SEC-147).
- **The sign-in** is [the one of step 5.6](../src/services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in), its last step another: the job hands the login to the agent service. Copilot gets one too (AGT-93): its program shows an address and a code instead of taking one, since it runs with `CI=true`, and the manifest says so (`signInCode`). Nothing refreshes that login: once it has lapsed, the user signs in again.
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
  the token lies beside it and is put anew as a further file is today (`follow`, `secret.put`: [as built](../src/interfaces/driver/spec/ARCHITECTURE.md#federated-google-credentials)); the credential proxy writes both to its `/tmp` for one mint.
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

**Export and import** (CFG-30 to CFG-33, SEC-136 to SEC-138). Two operations on the stack's own socket, which NAME alone opens and no container has. `run.sh` asks for both by the program that it starts for its token (rule 10). For `stack.export` root's program runs, in the sandbox service's container and in the credentials service's, a command of that service's that reads its own collections, and hands what both print to run.sh; neither service has an op for it, so whoever holds the driver's token, or the executor's, cannot ask. `stack.import` goes the other way by a program that runs in the sweep's container, which is a driver: it saves as the web UI does, checks included, once all of it has been checked. Which program runs in which container the compose file's template says, `x-claude-sandbox-exports` and `x-claude-sandbox-imports` of `compose.yml`, and no caller. So a secret crosses no network on the way out, and root's program reads none of it as a path or a command.

**The migration's part** (MIG-17 to MIG-19): the script writes the collections above into the volume itself, as it does the sessions. It reads the settings directory as NAME and follows no symbolic link, and stops before anything ends at what it cannot take over, a project's name that this version does not take among it. An authentication whose credential file is not JSON it leaves out, says so, and goes on.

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
- **A holder's program** lies on the driver interface's side, since it runs in the runs' image.
- **One recipe, three targets**, so that the layers with Debian's and Python's packages are shared where they are the same.
- **Nobody's user** (STK-40). In the images the user is `sandbox`, 1000. Compose and the broker start each container with NAME's uid, and mount over `/etc/passwd` a file of root's with that uid as `sandbox`, since `ssh` starts for no uid without an entry; `/home/sandbox` is open to every uid to pass through, and what lies in it is mounted and NAME's own. No path in a container has the user's name any more, so none can be the user's.
- **The host's certificates** go to root's program with `stack.up` and from there into each container, in place of the bundle that the image had; an image without a host's certificates is one for everybody. An image that install.sh builds from a clone has none either: they lie in the build's context, each step that fetches something has them mounted for itself alone, as the page build has since stage 5, and they are left out of the digest of the inputs (STK-39).

**From the registry** (STK-05, STK-39, CI-32 to CI-51). install.sh hands over digests; root's program knows the registry and the names from its own template, and pulls. So NAME can have the stack run any image that was ever pushed under these names and, as today, one built on the machine from a clone (the broker builds for NAME), and no image of another registry.

| | |
|---|---|
| **The archive** | `claude-sandbox.tar.gz` on the GitHub release with the tag `archive`, titled `main` (a tag named like the branch would have `git fetch origin main` fetch the tag). In its one top folder, `claude-sandbox-<commit>`: the host's part, and `images.json` with the digest of each image. It names which images go together, also where they were built for different commits; the commit without an image of its own needs no rule. Where an image that is due was not pushed, no archive is put there (CI-56). GitHub replaces no file of a release in one step, so the new one is uploaded under another name and two renames put it in place; a failure between them may leave the old one under another name until the next run that reaches the release (CI-50) |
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
| 6.2 | the token's life (AGS-08) | whether Copilot's token of `copilot login` lapses, and what refreshes it | the user signs in again (AGT-93): so it was built |
| 6.2 | the dashboard is not slower than in stage 5 | `GET /api/state` with 30 projects: no slower than with step 5.5's worker | the sandbox service answers what needs no check without the job |
| 6.3 | an `/etc/passwd` mounted for a uid the image does not know (STK-40) | as uid 1234, read-only root, no capability: `ssh`, `git`, `openconnect --version` and Python's `Path.home()` in each image | an entry for every uid from 1000 to 65535 in the image |
| 6.3 | what each image needs (STK-41) | the closure worked out from the code, each image started with it alone: every service answers, a run with every plugin starts, each driver is ready | a module imported by its name as a text is declared where it is imported |
| 6.3 | the weekly build finds newer packages | an image built on a base of two months ago against one built today: `openssl`'s version differs | the base image's digest is raised by the weekly run too |

<a id="open-for-stage-6"></a>
**Open**: whether Google takes the sandbox as a provider, which [a person tries](#to-be-tried-with-google) once it is built. **Not planned**: a sign-in to Google, or anything that renews a credential of the host's; a database in place of the file backend, which may come later through the storage port.

What each service keeps, and where it lies, is in [What each service keeps](../src/orchestration/spec/ARCHITECTURE.md#what-each-service-keeps); its working
files are in [What stays out of the port](../src/orchestration/spec/ARCHITECTURE.md#what-stays-out-of-the-port).

<a id="migrations"></a>
## Migrations

**The rule.** The product holds no migration code: install.sh, install-host.sh, the stack, the services and the drivers know a fresh installation and an update from one version of the stack to the next. Where a change needs more (a unit to remove, a session to end, a file to move or to write anew in another form), then:

- One script at the repository's root does all of it, and nothing else does any. Its head names the version it migrates from and the one it migrates to. The user runs it by hand, once; running it twice does no harm; it says what it did and what it left, and until it is through the version before still works.
- The product's part is a refusal that names the script, before anything changes, where an installation was not migrated. It tells by one thing, which the script removes last.
- The script has a section of requirements of its own (area `MIG`), and tests in files of their own. Once the user says that the migration is done, one change deletes all of it, the refusals too. An ID of it is never used again.

### The migration to the stack

`migrate-to-stack.py`, from the default branch's version of before this restructuring to the stack of stage 6 (MIG-01 to MIG-20, SEC-134, SEC-135). This part goes with it.

```mermaid
flowchart TD
  check["checks: root, whose broker, the volume, free space, Docker Engine 28.0 or later, what the user had entered (MIG-05 to MIG-07, MIG-18, MIG-20)"] --> say["one line says what ends (MIG-08)"]
  say --> drv["the drivers' and the sweep's units stopped"]
  drv --> ses["the old sandbox service stops each session, exit hooks run, 120 s at most (MIG-09)"]
  ses --> left["what is left of the runs' containers removed, the services' units stopped, the processes they had started beside them ended: the sessions' holders, the jobs' (MIG-10)"]
  left --> copy["the volume made, the copy (MIG-11, MIG-17)"]
  copy -->|"fails, or a signal"| back["the units started again, everything of before as it was (MIG-12)"]
  copy --> gone["units, old broker, launcher, environment file, service key and the two tokens removed; the sandbox service's unit last (MIG-13)"]
  gone --> rest["what it did, what it left, what comes next (MIG-15, MIG-19)"]
  rest --> next["install-host.sh, then install.sh: a fresh installation that finds the volume filled"]
```

| In NAME's home | In [the stack's volume](#the-stacks-volume) |
|---|---|
| of `~/.local/state/claude-sandbox`: `sessions/` but for `runs/` and the socket in it, `runs/`, `agent/homes/` and `agent/runs/`, `plugin-data/` | the same places below `state/` |
| `~/.local/share/claude-sandbox/data/` | `data/data/` |
| the settings directory: `settings.json`, `roles.json`, `groups/`, `projects/`; `auth.json`, `auth-files/` | the collections of [step 6.2](#step-62-what-the-user-has-entered-is-the-sandboxs): the sandbox service's below `state/sessions/`; the credentials service's below `state/credentials/` |
| **not**: the open runs' working files, sockets, credentials and keys, `credentials/`, `credproxy/`, `delegation/`, `poll/` | the sessions have ended, and the stack makes its own |
| **not**: `~/.agent-workspaces` | what lies there is of runs whose end was missed; the next run would remove it (MIR-11). In the home it stays for whoever wants something out of it |
| **not**: `~/.local/share/claude-sandbox/vscode/` | VS Code's extensions and settings of the runs that are kept, which lie otherwise in the stack: such a run starts VS Code afresh |

- **How the old service is asked.** It listens on `sessions/daemon.sock` and speaks version 1 of the wire: one line of JSON for each request, the driver's without a token: `{"v":1,"op":"hello","args":{}}`, then `list` or `stop` with `{"id"}`. That no run is open or ending any more is seen by its records, `sessions/runs/<run>/run.json`: the last one goes once the run's job has ended.
- **Before install-host.sh, not after**: the old broker's restart alone ends every session within some 8 s, whoever does it. So install-host.sh refuses while that broker is there (MIG-02).
- **How each tells.** install-host.sh by root's copy of the broker: a `broker.py` with neither a `stack.py` nor `.unfinished` beside it, the mark of a run of this version's install-host.sh that was cut short; it opens nothing of the home (INST-16). install.sh by the user unit `claude-sandbox-sandbox.service`, which no version of the stack has.
- **A copy cut short.** The script makes a mark in the volume before it copies (`.migrating`, which nothing of the product reads), and removes it last. With the mark and the unit there, the next run empties the volume and copies anew, since the old version may have run in between. Without the mark, what is in the volume is somebody's, and the script stops (MIG-06).
- **The copy as root** (SEC-134) opens every directory by its descriptor and follows no link (`os.fwalk` with `dir_fd` does). It needs no container and no image. A directory to copy that is itself a link, and a project's data directory that is one, stop the script before anything ends, since the copy would leave out what they lead to; the link is named.
- **What the user had entered** (MIG-17, MIG-18) is read as NAME, not as root, each directory on the way opened by its descriptor. A symbolic link, the settings directory itself or anything in it, stops the script, naming it, before anything ends: the file itself is to be put there. So does a project's name that this version does not take (CFG-21). An authentication whose credential file is not JSON stops nothing: it is left out, and named at the end (MIG-19). It is read twice, first for the checks and anew for the copy, since the old web UI runs until then.
- **Another form.** What a session's or a run's record of the version before says otherwise than the stack writes it (that prompts wait, say, in a session that has ended), the script puts right in the copy, so that no service has to know of it (MIG-01).
- **How long nothing runs**: from the end of the sessions until install.sh is through, the copy and the images' first build among it, so some minutes. The old version cannot serve on beside it: it has the ports and the broker.
- **A session the script could not end** is copied as one that runs. It has no container in the stack, so the new sandbox service takes it as stopped at its start (SBX-49), and it can be resumed like the others.
- **The old directories** stay as they are, for whoever wants something out of them, and are never read again. To go back to the version before is to check it out and run its two installers: what lies there, the settings among it, is what it goes by.
- **A project's data** could be put into `~/.local/share/claude-sandbox/data/<project>` by hand. What is there is copied; what is put there later reaches no sandbox. The user decided so. The version before kept it below `$XDG_DATA_HOME` where that was set: whoever has it there moves it to `~/.local/share` first, as the script's head and the README say.

## How a run boots

```
a driver (run.sh, the web UI, the orchestrator) hands the sandbox service the run's arguments and environment
  ├─ the stack's executor, for the sandbox service (the job `plan`: the driver interface, src/interfaces/driver/host/runs.py): asks the
  │  services for the settings, resolves the agent and the enabled plugins, validates config + capabilities, asks for the
  │  authentications the run names: the run's plan (USR-02). The sandbox service makes the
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

## Feature mechanics

| Feature | Where |
|---|---|
| Image build skipped when inputs unchanged | label digest on the image (`image.py`) |
| Docker build cache sized once | `src/orchestration/host/configure-build-cache.sh` |
| Agent user takes the host uid | `entrypoint.sh` (`HOST_UID`) |
