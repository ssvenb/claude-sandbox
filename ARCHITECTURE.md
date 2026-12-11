# Architecture of claude-sandbox

How the sandbox is built: its layers, interfaces and the rules the code is held to.
What it must do is in [REQUIREMENTS.md](REQUIREMENTS.md); how to start, in [README.md](README.md).

## Architectural requirements

Two rules every change is held to:

- **The core is plugin-agnostic.** `src/`, `drivers/`, `agents/`, `run.sh`, the `Dockerfile` and
  the web UI's own code work with no plugin enabled, or with none in `plugins/` at all: a project
  file holding nothing but its group (`{"group": "work"}`) starts a run, its agent in an empty
  `/workspace`. The core reads no plugin's manifest settings, and runs or writes nothing of a
  plugin's by name. Every value the core hands the stages (`REPO_URL`, `TARGET_BRANCH`, …) it
  declares itself (`kernel.json`) and works out itself.
- **Plugins are independent of each other.** Plugins may read and set the same variables and
  use the same core mechanisms (`pass_*`, sources and actions, `web_*`, the agent service, the
  [token interface](#the-token-interface)). A plugin never uses
  another plugin's scripts, binaries, files or host paths, and never depends on a value that only
  another plugin sets. Where it reads one the core may leave unset, it works without it. It depends
  on no other plugin's stage running before its own: `priority` orders stages, it is not a
  dependency. The manifest therefore has no `requires`, and no `conflicts` or `provides`, which
  exist only to relate plugins to each other. Where one plugin needs what another holds (the
  github plugin a token token-auth mints), it asks a core mechanism (the token interface) that
  names neither, and goes on without where no enabled plugin answers (PLG-35).
- **Adding a plugin or an agent changes nothing in the kernel.** A new directory under
  `plugins/` or `agents/`, with its manifest and its stage scripts, is all there is to it: the core
  finds it there, nothing in `src/`, `drivers/`, `run.sh`, the `Dockerfile`, `kernel.json` or the web
  UI's own code lists or names it. The agent setting's choices are the agents shipped, worked out
  where the kernel's manifest is read (`config.kernel()`), not a list kept in `kernel.json`. The
  kernel changes only for a feature of its own: a mechanism every plugin or agent may use.
- **The core and the installers are driver-agnostic.** Nothing in `src/`, `install.sh` or
  `install-host.sh` names a driver: the installers find the drivers under `drivers/` and install
  what each one's [manifest](#anatomy-of-a-driver) declares, in one place for all of them (its
  launchers, its systemd units, user or system, its flags), and run its install hook for what a
  manifest cannot declare. Adding a driver is a new directory under `drivers/` with its
  `driver.json`; what belongs to one driver but lives at the repo's root (the root `run.sh`, the
  cli driver's; `web/`, the web driver's pages) stays there, and only its driver's manifest or
  hook names it.

What several plugins share is therefore the core's: the repo (git-workspace's `repo` setting, a git URL,
which the core hands every stage as `REPO_URL`), the branches
(`RUN_BRANCH`, `TARGET_BRANCH`), the paths a push may change (`PUSH_PATHS`, a JSON list of glob
patterns: whichever plugin holds the run's push credentials sets it, from what its role allows, and
a branch guard checks pushes against it; unset, any path) and the run's mirror of `/workspace` on this machine
(`workspace_mirror`, `WORKSPACE_MIRROR`). [tests/test_architecture.py](tests/test_architecture.py)
refuses a plugin that uses another's files or variables, [tests/test_manifests.py](tests/test_manifests.py)
a manifest that relates a plugin to another.

## Layers

The core is five layers under [src/](src), and what is written against them beside it:
[plugins/](plugins), [agents/](agents) and [drivers/](drivers).

```
                  ┌────────────────────────┐ ┌───────────────────────────────┐ ┌──────────────────────────────┐
  implementations │ drivers/cli            │ │ drivers/web  (own architecture│ │ drivers/orchestrator         │
  (outside layers)│  run.sh: the launcher  │ │  api/ → domain/ → infra/)     │ │  the delegation service      │
                  └───────────┬────────────┘ └───────────────┬───────────────┘ └──────────────┬───────────────┘
                              └──────────────────────────────┼────────────────────────────────┘
                                                             ▼
 ╔═════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L5  DRIVER INTERFACE        src/interfaces/driver/{host,container}                    composition root  ║
 ║     config: system · groups · roles · projects · scopes → resolved settings                             ║
 ║     (auth.json only as a path: its secrets are read by the token providers and the credential proxy)    ║
 ║     which plugins and which agent run  →  their stages, in order  →  a run's sandbox                    ║
 ║     runs: start · resume · remove · the same as a process of its own                                    ║
 ║     sessions: the session daemon's client      views: the polling service's client, and its jobs        ║
 ║                                                (a project's catalog, one source or action call each)    ║
 ╚══════════════╤══════════════════════════════════════╤══════════════════════════════════╤════════════════╝
                │ loads                                │ loads                            │ relaxed:
                ▼                                      ▼                                  │ uses L3
 ╔═══════════════════════════════════════════╗  ╔═══════════════════════════════════╗     │ directly
 ║ L4  PLUGIN INTERFACE  interfaces/plugin/  ║  ║ L4  AGENT INTERFACE               ║     │
 ║  plugin.json · plugin.py: register(api)   ║  ║     src/interfaces/agent/         ║     │
 ║  (host hooks · sources · actions · tie/map║  ║     agent.json · host/ container/ ║     │
 ║   · declarations) · host.sh/web.sh (bash, ║  ║  ┌─────────────────────────────┐  ║     │
 ║   until removed) · container/: shell      ║  ║  │ agents/claude agents/copilot│  ║     │
 ║  ┌─────────────────────────────────────┐  ║  ║  │  agents/deepseek            │  ║     │
 ║  │ plugins/*                           │  ║  ║  │  host/routes.py             │  ║     │
 ║  │  token-auth → provides tokens       │  ║  ║  │  host/credentials.py        │  ║     │
 ║  │  github → gh, git; PRs, issues, CI  │  ║  ║  └─────────────────────────────┘  ║     │
 ║  │  upstream-proxy → routes   …        │  ║  ║                                   ║     │
 ║  └─────────────────────────────────────┘  ║  ║                                   ║     │
 ╚════════╤══════════════════════════════════╝  ╚════════╤══════════════════════════╝     │
          │ the services; of sandbox,                    │ the same                       │ of sandbox,
          ▼ its stage helpers alone                      ▼                                ▼ the sandbox too
 ╔═════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L3  SERVICES                 src/services/<name>/{host,container}/                                      ║
 ║ ┌─────────────────────────────────────────────────────────────────────────────────────────────────────┐ ║
 ║ │ sandbox                                                                                             │ ║
 ║ │  stage helpers (for layers 4 and 5 and the services below)                                          │ ║
 ║ │    spec.sh, spec.py: pass_* · sibling_pass · on_exit · after_host_stages · die                      │ ║
 ║ │    sandbox_docker, docker.py: the host's Docker for a plugin's own script                           │ ║
 ║ │    container/chat-wire.mjs: the chat events every agent's bridge speaks                             │ ║
 ║ │  the sandbox itself (for layer 5 alone)                                                             │ ║
 ║ │    stage.py: a run's host stage as a process, alive while the run is (Python hooks in it,           │ ║
 ║ │      bash ones in its one shell)                                                                    │ ║
 ║ │    sandbox.py: the run's image and container, built · started · removed                             │ ║
 ║ │    the session daemon (daemon.py · sessions.py · client.py · holder.py): one process per user,      │ ║
 ║ │      every held run and its conversation, for whichever driver asks                                 │ ║
 ║ └─────────────────────────────────────────────────────────────────────────────────────────────────────┘ ║
 ║ ┌────────────────┐ ┌──────────────────┐ ┌─────────────────────┐ ┌────────────────┐ ┌──────────────────┐ ║
 ║ │ agent          │ │ credentials      │ │ credproxy           │ │ delegation     │ │ poll             │ ║
 ║ │ plugins say,   │ │ register, mint,  │ │ host/ proxy.py      │ │ the contract:  │ │ the polling      │ ║
 ║ │ the agent gets:│ │ refresh, mount at│ │  routes · auth      │ │ an orchestrator│ │ service: one     │ ║
 ║ │ briefing,      │ │ /run/credentials;│ │  providers; keys    │ │ asks, the host │ │ process per user;│ ║
 ║ │ policy, launch │ │ the token        │ │  never leave the    │ │ serves;        │ │ jobs on intervals│ ║
 ║ │ wrapper, home, │ │ interface:       │ │  host               │ │ delegation_    │ │ with timeouts ·  │ ║
 ║ │ who it is; its │ │ provide_token ·  │ │ container/          │ │ serve; its     │ │ cache · compose  │ ║
 ║ │ SDK, CLI       │ │ token            │ │  forward.py         │ │ client         │ │ get · subscribe ·│ ║
 ║ │                │ │                  │ │                     │ │                │ │ want · refresh · │ ║
 ║ │                │ │                  │ │                     │ │                │ │ action           │ ║
 ║ └────────────────┘ └──────────────────┘ └─────────────────────┘ └────────────────┘ └──────────────────┘ ║
 ║       (no service talks to another, but for the sandbox service's stage helpers)                        ║
 ╚════════════════════════════════════════════════════╤════════════════════════════════════════════════════╝
                                                      │ ONLY L3 uses L2 (strict)
                                                      ▼
 ╔═════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L2  DOCKER ORCHESTRATION    src/orchestration/{host,container}/                                         ║
 ║  host/       the host's Docker (the broker's client, or your own docker) · the image:                   ║
 ║              its tag per variant, whether it needs building, one build at a time                        ║
 ║  container/  entrypoint (as root) → setpriv → agent-setup (as node): two places to run                  ║
 ║              a script during the boot, which the image fills                                            ║
 ╚════════════════════════════════════════════════════╤════════════════════════════════════════════════════╝
                                                      │ ONLY L2 talks to L1 (strict)
                                                      ▼
 ╔═════════════════════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L1  BROKER   src/broker/        root · socket-activated · typed {"v":1,"op":…} API                      ║
 ╚════════════════════════════════════════════════════╤════════════════════════════════════════════════════╝
                                                      ▼
                                                 Docker daemon

  beside the layers:  src/common   where the checkout is · a refusal (Die) · a line said (say)
                                   layers 3, 4 and 5 may use it; it uses nothing
```

The rules, which [tests/test_architecture.py](tests/test_architecture.py) holds the code to:

- **A layer uses only the one below it.** Layer 5 may use layer 3 as well (the driver interface
  has the sandbox service hold a run's host stage and build and start its sandbox): the one
  exception. So only the services use layer 2, and nothing but layer 2 uses the broker.
- **Components of one layer do not use each other**: no service another service, no plugin another
  plugin or the agent, no agent a plugin, no driver another driver. What a plugin has for the agent
  goes through the agent service; what one plugin takes from another (a container beside the
  sandbox) comes through its interface. One thing every service may use of another: the sandbox
  service's stage helpers (below), since a service hands the sandbox a mount or a value as a
  plugin does.
- **The sandbox service is two things, told apart by the file.** Its *stage helpers* are what a
  host stage is sourced with (`spec.sh`, and `spec.py` for its Python: `pass_*`, `sibling_pass`, `on_exit`,
  `after_host_stages`, `die`, `sandbox_docker`), the host's Docker for a plugin's own script (`docker.py`) and the
  chat events an agent's bridge speaks (`container/chat-wire.mjs`): layers 4
  and 5 and the other services may use them, and so every plugin and agent. *The sandbox itself*
  is everything else of it (`stage.py`, a host stage as a process; `sandbox.py`, a run's image and
  container: built, started, removed; the [session daemon](#the-session-daemon) and its client):
  the driver interface's alone. A plugin that could start or
  remove a run's sandbox, or talk to another run's agent, would be a second place a run is put together.
- **An implementation uses its interface and what that may use**: a plugin the plugin interface
  and the services (of the sandbox service, its stage helpers); an agent the same through the agent
  interface; a driver the driver interface alone.
- **`src/common` is beside the layers**: where the checkout is, a refusal (`Die`) and a line for
  whoever watches (`say`), which layers 3, 4 and 5 all need and which is none's own. They may use
  it, and it uses nothing. A driver gets the same names from its interface.
- **Host and container sides are apart**, the same way in every component: `host/` runs on your
  machine, `container/` in the image. The broker alone, which only ever runs on the host (as root),
  has no such split: its files are in `src/broker` itself. Neither names the other's files, and the image copies only
  `container/` directories, each under the path it has in the checkout
  (`/usr/local/lib/sandbox/<component>/container`).
- **Plugins and agents do not talk through variables.** A run's bash stages share one shell on the
  host, its `plugin.py` hooks one process, and all of them the container's environment, so they could. A plugin or an agent reads only its own variables (it
  sets them, or its manifest declares them), what the core hands every stage (below), and the
  machine's own environment. A variable another plugin or agent sets or declares is theirs: what
  several need belongs to the core.
- **A driver reads no manifest and runs no hook itself.** What the sandbox ships (plugins, agents,
  the sandbox's own settings) it asks the driver interface for (`catalog.py`), and an agent's hooks
  (its sign-in, its sign-in check, its follow-up, its suggestions) the driver interface runs for it
  and returns their results (`agents.py`: `sign_in`, `sign_in_code`, `signed_in`, `after_sign_in`,
  `suggest`). Where an agent lives and how its hooks are laid out never leave the interface, so a
  second driver uses the same code rather than a copy of it.

"Uses" is what can be read off the code: a Python import, a path into another component (sourced,
run or read), a call of a shell function another component defines, a read of a variable. A
comment may name anything.

What the core hands every stage, and so every plugin and agent may read:

| Variable | What |
|----------|------|
| `WORKSPACE_MIRRORS`, `WORKSPACE_MIRROR` | where every run's mirror of `/workspace` is on this machine; the run's own, once a host.sh asked for it (`workspace_mirror`), else "" |
| `REPO_URL` | the git URL the repo is cloned from: the project's URL ("" for none, and for a group's run) |
| `RUN_ID`, `RUN_DATE`, `RESUME` | the run: its id, the day it was created, whether it is resumed |
| `AGENT`, `ENABLED_PLUGINS`, `SANDBOX_ROLE`, `SANDBOX_DEMO` | what runs, as which role, and whether the run has a demo (`1`: its role's `demo` on and a plugin's `demo` settings on, DEV-74; else `0`) |
| `PROJECT_CONFIG_FILE`, `PROJECT_CONFIG_JSON`, `SANDBOX_AUTH_FILE` | the project's file, the run's merged configuration, where the authentications are (their contents never) |
| `PLUGIN_NAME`, `PLUGIN_DIR` / `AGENT_DIR` | the plugin or agent being sourced |
| `SANDBOX_WEB_BIND`, `SANDBOX_WEB_NAME`, `SANDBOX_WEB_SUBDOMAINS` | where the web UI listens, when a run is its session |
| `SANDBOX_GROUP` | the run's project group: its project's, or the one `--group` names (a project group's run, with no repo) |
| `TARGET_BRANCH` | where the run's work lands: the role's `targetBranch` for the project's group ("" for the repo's default branch, or when the project's `roleTargetBranch` is off); in the container too, where git-workspace expands its `{branch}` to the run's branch |
| in the container: `HOST_UID`, `RUN_BRANCH`, `AGENT_UI`, `AGENT_TASK`, `SANDBOX_LIB` | its user's uid, a branch it was started on, chat or terminal, its first message, where the core's container sides are |
| for the agent: `AGENT_PROMPT`, `AGENT_LAUNCH_CMD`, `AGENT_MCP_SERVERS` | its briefing, its launch command and the MCP servers plugins gave it, as the agent service has them |

The list is `STAGE_ENV` in [tests/test_architecture.py](tests/test_architecture.py), which holds
the code to it.

| Layer | Component | Host side | Container side |
|-------|-----------|-----------|----------------|
| 1 | [src/broker](src/broker) | `broker.py` (the root service), `sandbox_api.py` (the typed operations it shares with its client): see [The Docker broker](#the-docker-broker) | — |
| 2 | [src/orchestration](src/orchestration) | `sandbox_docker.py` (the host's Docker: the broker's only client, or your own docker), `image.py` (tag, inputs, one build at a time) | `entrypoint.sh` (the agent's user, `/workspace`, the root stage, the drop to `node`), `agent-setup.sh` (the agent stage), `sandbox-node-bins.sh` |
| 3 | [src/services/sandbox](src/services/sandbox) | its stage helpers: `spec.sh` (what a host stage is sourced with: `pass_*`, `sibling_pass`, `sandbox_docker`, `after_host_stages`, `on_exit`, `die`), `spec.py` (the same helpers for a host stage's Python, run in its shell), `docker.py` (the host's Docker for a plugin's own script); the sandbox itself, for the driver interface alone: `stage.py` (a host stage as a process, and the Python it asks for), `sandbox.py` (a run's image and container: built, started, removed), and the [session daemon](#the-session-daemon): `sessions.py` (every held run and its conversation), `daemon.py` (serves them on a socket), `client.py` (asks it), `holder.py` (holds one session's process) | `chat-wire.mjs`, the wire the agents' chat bridges speak (a stage helper: an agent may use it) |
| 3 | [src/services/agent](src/services/agent) | `agent-service.sh`: the agent's home for a sibling container (`AGENT_HOME_SPEC`), credentials a plugin brings (`agent_auth_provide`) | `agent-service.sh`: the briefing (`agent_brief`), the tools (`agent_mcp_server`, `agent_mcp_tool_limit`, `mcp_tools.py`), the managed policy (`agent_settings_add`, `merge-settings.py` over `settings-base.json`), the launch command (`agent_launch_wrap`), who the agent is (`agent_identity`); `chat-bridge.mjs`, how a chat bridge finds its agent's SDK and CLI |
| 3 | [src/services/credentials](src/services/credentials) | `credentials.sh`, `credentials.py`: `register_credential`, minted once every host stage is done, refreshed for the life of the run; `tokens.py`, the [token interface](#the-token-interface) (`provide_token`, `token`) | the files at `/run/credentials` (a read-only mount) |
| 3 | [src/services/poll](src/services/poll) | the [polling service](#the-polling-service): `daemon.py` (one process per user: the jobs it was handed, on their intervals, with their timeouts; the cache; `get`, `subscribe`, `want`, `refresh`, `action`), `compose.py` (a project's view from its sources' results: priority, then tie and map), `client.py` (asks it, starting it where none runs) | — |
| 3 | [src/services/delegation](src/services/delegation) | `contract.py`: the delegation contract (the requests an orchestrator's agent may make of the sessions of its project group, and their answers); the service's side of it (where it listens, `open` and `close`); `delegation.sh` (`delegation_serve`, a stage helper: asks the user's service for the run's socket, mounts it read-only at `/run/delegation`, closes it with the run; where the service does not answer, the run is refused with its caller's `--how-to-start`, as the core names no driver that serves it) | `delegation.py`, the contract's client: what a plugin's tool asks through |
| 3 | [src/services/credproxy](src/services/credproxy) | `credential-proxy.sh` (`credential_proxy_serve`), `proxy.py`: see [The credential proxy](#the-credential-proxy) | `credential-proxy.sh` (`credential_proxy_forward`), `forward.py` |
| 4 | [src/interfaces/plugin](src/interfaces/plugin) | `plugins.py` (which plugins run, and whether each is a `plugin.py` or a bash one), `api.py` (what `register(api)` is handed, and the run and view contexts its hooks, sources and actions get), `plugins.sh` (sources their `host.sh` and `web.sh` until those are removed; `web_*`, `plugin_siblings`, `plugin_spec`), `config.sh` (`plugin_config`) | `plugins.sh` (runs their `root-init.sh` and `agent-init.sh`, hands their `settings.json` to the agent service) |
| 4 | [src/interfaces/agent](src/interfaces/agent) | `agents.py` (which agent runs, and its version), `agents.sh` (sources its `home.sh` and `host.sh`) | `agents.sh` (runs its `agent-init.sh` and `launch.sh`, says who it is, opens and closes its briefing) |
| 5 | [src/interfaces/driver](src/interfaces/driver) | `config.py`, `scopes.py`, `auth.py`, `kernel.json` (the configuration, `REPO_URL` among it), `catalog.py` (what the sandbox ships, for a driver), `delegation.py` (the delegation contract, for the driver that serves it), `agents.py` (an agent's hooks, run for a driver), `runs.py` (a run, and what a driver may ask without starting one), `sessions.py` (the runs held on this machine, for a driver: a run as a session of the session daemon), `views.py` (the projects' views, for a driver: the polling service's client, and the jobs it runs: a project's catalog, one source or action call), `environment.py` (the host services' environment file), `terminal.py` (a terminal attached to one), `stage.sh` (the host stages, in order) | `root-stage.sh`, `agent-stage.sh` (the boot's stages, in order) |
| — | [src/common](src/common) | `SANDBOX` (the checkout), `Die` (a refusal), `say` (a line said at once): for layers 3, 4 and 5 | — |

A driver is anything that starts runs for someone: [drivers/cli](drivers/cli) is `run.sh`, a run
with your terminal attached to it, [drivers/web](drivers/web) the web UI's server, and
[drivers/orchestrator](drivers/orchestrator) what an [orchestrator](REQUIREMENTS.md#orchestrator)'s agent starts
runs through: one long-running service per user, serving every orchestrator run the delegation
contract, started by its systemd unit (user or system) or by hand, never by a run. What each driver
wants installed (its launchers, its units, its flags of `install.sh`) it declares itself in its
`driver.json` (see [Anatomy of a driver](#anatomy-of-a-driver)). All three use the one driver
interface: its Python (`interfaces.driver.host`: `config`, `scopes`, `auth`, `catalog`, `agents`, `runs`, `sessions`, `views`, `terminal`) in their own
process, and, for a run that must outlive them, a session: the same run as a process of its own
(`runs.command()`, which takes `run.sh`'s arguments), held by the session daemon (`sessions`).
What a project's plugins show (its pull requests and their CI, its issues, its branches) the web UI
and the delegation service both read from the [polling service](#the-polling-service) (`views`),
which runs each plugin's sources once for both.

#### The host processes and their environment

```
 web UI server (drivers/web)     delegation service (drivers/orchestrator)    run.sh (drivers/cli)
   │ sessions · views              │ sessions · views (wait_sessions)            │ sessions
   │                               │      ▲ /run/delegation/<run>: a run's own   │ (in a terminal:
   │                               │      │ socket, mounted into its container   │  its shell's env)
   ▼                               ▼      │                                      ▼
 session daemon   ~/.local/state/claude-sandbox/sessions/daemon.sock ─── holder.py, one per session
   └─ a run as a process of its own: its host stage (stage.py), its image, its container
 polling service  ~/.local/state/claude-sandbox/poll/daemon.sock
   └─ one process per call: the driver interface's job (a project's catalog; one source; one action)
      on the project's configuration without a role, under its plugin's timeout
```

Four host services run per user: the web UI server and the delegation service (each a driver's
systemd unit, or started by hand), and the session daemon and the polling service (each started
on demand by the first driver that asks, through the driver interface's `sessions` and `views`,
and gone a minute after nobody asks). All four take their environment from one file,
`~/.config/claude-sandbox/environment`, which `install.sh` writes on every run from its own
(INST-88, INST-89): `PATH`, and `SANDBOX_PROJECTS_DIR`, `SANDBOX_AUTH_FILE` and
`SANDBOX_DELEGATION_DIR` where it sets them. Each loads it itself, as the user, at start
(`interfaces.driver.host.environment`, INST-90), over what it inherited; one of those the file lacks
is unset. A missing file, or one that is a link, not the user's own or writable by others, stops
the service with the file named (INST-91, INST-94): whoever writes it picks `PATH` for all four. No
unit has systemd read it (`EnvironmentFile=`): systemd reads as root, and a link planted there would
hand NAME the `NAME=VALUE` lines of a root-only file (INST-95). The units' own `PATH` (INST-69,
INST-84, INST-86) stays, as what starts a service before it reads the file. `run.sh` in a terminal
reads no file (INST-92): its runs take the shell's environment, as a session takes its starter's.

#### The session daemon

A run that must outlive whoever started it is a **session**: its process is held, and all that
is known of it kept, by one daemon per user ([src/services/sandbox/host](src/services/sandbox/host):
`daemon.py`, started by the first driver that asks and gone again a minute after nothing runs and
nobody asks). So no driver owns a session: what the web UI started, `run.sh --list` lists, what
`run.sh` started in a terminal is on the dashboard, and neither a restart of the server nor a
closed terminal ends anything.

```
 driver (the web UI's server, run.sh)                the driver interface's sessions.py, terminal.py
      │  start · list · attach · prompt · tell · stop · remove · watch
      ▼                                             one JSON line a request, on
 session daemon   daemon.py, sessions.py           ~/.local/state/claude-sandbox/sessions/daemon.sock
      │  every session: who it is (its run, its starter's project, role and branch),
      │  and a chat's conversation: its events folded, the prompts typed before its agent
      │  was ready, the question that is open, its side chats
      ▼
 holder.py, one per session    keeps what the process prints, takes what it is sent; on pipes (a
      │                        chat) or on a terminal of its own (a run started in a terminal)
      ▼
 the run, as a process of its own (runs.command()): the host stage, the image, the container
```

- **The conversation lives in the daemon**, once. A driver is told it whole (a snapshot) and
  then event by event (`attach`), and what a list says of every session whenever that changes
  (`watch`); it keeps none of it. The web UI's server mirrors the list and adds what only a
  dashboard knows (a tool call in a few words, the run's checkout and items, the role a new run takes).
- **A session's process is its holder's**, not the daemon's: the daemon leaving, being updated
  (a driver of newer code has the running one make way, and starts its own) or crashing ends no
  session. The next daemon takes every session back from its folder, running or ended; one whose
  holder went without a word (the machine rebooted) is ended and marked lost, for its starter to resume.
- **A session runs with its starter's environment**, handed over when it is started: whichever
  driver asked first started the daemon, and its environment is nobody else's.
- **One run, one session.** A session carries a key (its project and run id); the daemon hands
  back the live one of that key rather than start a second container on its branch, whichever
  driver asks, and a resumed run takes over from its ended session: its name, and what was typed
  and picked but never reached its agent.
- **Stopping is the daemon's**: it hangs up the session's process and removes the run's container
  (`sandbox.py`), so the sandbox service is the one place a run's sandbox is built, started and ended.
- **Agent-agnostic**: the daemon knows the chat events of `container/chat-wire.mjs` and no agent;
  what a session runs (`argv`) and what it is a session of (`meta`) are its starter's business.

- **Two kinds of session.** A *chat* is an agent behind its chat bridge, on pipes: the daemon
  understands what it prints, and keeps its conversation. A *terminal* session is a run on a
  terminal of its own (its holder's), which is what `run.sh` starts in a terminal: bytes both ways,
  nothing of them understood, what it printed kept by its holder alone. Whoever attaches
  ([terminal.py](src/interfaces/driver/host/terminal.py)) is shown the last of that, then what
  comes, types into it, and has its terminal's size taken over; a daemon that went meanwhile is
  attached to anew from the last byte shown, without a word. The web UI lists a terminal session
  with its project's (it works until it ends, and is stopped and deleted there like any), and its
  page says where to attach.

A session carries what its starter says it is (`meta`): its project, role and branch; of a project
group's run (an orchestrator's) its `group`, its project empty; of a run an orchestrator started its
`parent`, that orchestrator's run id.

`run.sh --list` prints them: each session's id, project (`@<group>` for a project group's run), run,
role, parent, status, start and name;
`run.sh --attach <id>` and `run.sh --stop <id>` take a session's id or its run's.

**Where new code goes.** What every driver should see or do of a held run (a new thing to ask of
a session, a new kind of session): the session daemon, and the driver interface's `sessions`.
What Docker itself is asked (a new operation, a new field of a container):
layer 2, which only the services use. Something a plugin needs from Docker (a new kind of thing to
hand the container, a new `pass_*`): the sandbox service's stage helpers. What builds, starts or
ends a run's sandbox: the sandbox service itself, which only the driver interface uses. Something
several plugins or agents need otherwise (a credential, a proxy, a word to the agent): a service
of its own under `src/services`, with its `host/` and `container/`. A new hook for plugins or agents (a stage, a manifest key): their interface. What a
run is, or what configures it: the driver interface. A new way to start runs (a bot, a scheduler):
a directory under `drivers/`.

## How a run boots

```
run.sh (host: drivers/cli → the driver interface, src/interfaces/driver/host/runs.py, Python)
  ├─ loads the project's file, resolves the agent and the enabled plugins, validates config + capabilities
  ├─ the host stage (the sandbox service's stage.py: one process, with stage.sh as its one bash, alive until the
  │  container is gone; the on_exit hooks, Python and bash, run then)
  │    ├─ the agent's home.sh, each enabled plugin's host stage in priority order (its plugin.py's on_start hooks, in
  │    │  this process; or its host.sh, in the run's one bash), then the agent's host.sh, add to the sandbox's spec
  │    ├─ runs what they left for after (after_host_stages), in the order registered
  │    └─ mints the credentials they registered (asking the token interface's providers where a
  │       plugin registered a token another provides), mounts them at /run/credentials (ro), refreshes them
  ├─ the sandbox service (src/services/sandbox/host/sandbox.py), handed the build args and the spec:
  │    docker build --build-arg AGENT=... --build-arg ENABLED_PLUGINS=... (skipped when nothing it reads changed)
  └─ sandbox.create + sandbox.start (the Docker broker, or your docker) → entrypoint.sh (root; layer 2)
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

What the plugins have for the agent on the way goes through the agent service
([src/services/agent](src/services/agent)), never to the agent itself:

- **`agent_brief TEXT...`** (or its stdin) adds to the agent's briefing (Claude: system prompt;
  Copilot: first message), which opens with the briefing of the role the run takes. Stage script
  stdout is *not* visible to the agent, so anything the agent must know has to go this way. The
  agent gets it as `$AGENT_PROMPT`.
- **`agent_mcp_server [--timeout SECONDS] NAME COMMAND [ARG...]`** gives the agent a stdio MCP server: what a plugin
  offers the agent to *call* (dev-server's server, gcp-vm's VM) is a tool, whose description says
  what it is, rather than a paragraph of the briefing. The agent gets them as `$AGENT_MCP_SERVERS`
  (`{NAME: {command, args, timeout?}}`, `timeout` in milliseconds: how long the agent waits for one of its tool calls, for a
  long poll's tool such as the orchestrator's `wait_sessions`): Claude in `~/.claude.json`, Copilot with `--additional-mcp-config`
  (its chat bridge: the session's `mcpServers`), each taking `timeout` as its config does. An agent whose tool-call time
  no server's config raises says so from its agent stage with **`agent_mcp_tool_limit SECONDS`** (deepseek: dsh's MCP
  client gives an ACP session's servers 60 s), and a plugin whose tool is a long poll reads it (`agent_mcp_tool_limit`,
  no argument) to keep within it (the orchestrator's `orchestrator-mcp --agent-limit`, whose waits then last 15 s less). A plugin writes one with
  `src/services/agent/container/mcp_tools.py`, which runs its tool calls one at a time, in order, and leaves one the agent
  cancels (`notifications/cancelled`) to end on its own, unanswered, so that a long poll cancelled holds up no call after it (ORC-109). What the agent must *know* before it acts (its
  branch, its sudo, its tokens) stays in the briefing.
- **`agent_launch_wrap COMMAND`** has the agent started by a wrapper: `$AGENT_LAUNCH_CMD`, which is
  empty for the agent's own default (`claude`, `copilot`).
- **`agent_identity FIELD`** says who the agent is (`name`, `gitName`, `gitEmail`, `branchPrefix`,
  from its manifest), for a plugin that works in its name: git-workspace's commits and branch.

## The agent interface

### Anatomy of an agent

An agent is a directory under `agents/<name>/`. Only `agent.json` is required; the scripts are
**sourced**, exactly like plugin stage scripts.

| Path | Runs as | When |
|------|---------|------|
| `agent.json` | — | read on the host, before anything else |
| `install.sh` | root | image build, only for the selected agent |
| `host.sh` | you | on the host, **after** every plugin's `host.sh` |
| `agent-init.sh` | `node` | in the container, before the plugins' agent stage |
| `launch.sh` | `node` | last: turns `$AGENT_PROMPT` into flags and starts the agent |
| `web/index.tsx` | your browser | the agent's own part of the web UI, bundled with it when it is built: its items in the dashboard's menu |
| `chat.mjs` | `node` | in place of the agent's TUI for a web chat (`run.sh --chat`): drives the agent through its SDK and speaks the chat events of [src/services/sandbox/container/chat-wire.mjs](src/services/sandbox/container/chat-wire.mjs) on stdio (and finds its SDK and CLI with [src/services/agent/container/chat-bridge.mjs](src/services/agent/container/chat-bridge.mjs)) |

`agent.json` carries `name`, `description`, `managedSettings` — the path the agent reads its
managed (enterprise) policy from, which is where plugin `settings.json` fragments are merged.
Omit it and no policy file is written. Like a plugin, it declares the types of authentication its
settings take in `authTypes` (see [Authentications](REQUIREMENTS.md#authentications)). An optional `git` block names the agent in the repo, and
`git-workspace` reads it:

```json
"git": { "branchPrefix": "claude-code", "userName": "Claude Code" }
```

The branch becomes `<branchPrefix>/<yyyymmdd>-<RUN_ID>` and commits are authored under that name;
an agent that omits the block falls back to its own directory name (`copilot/20260902-1a2b3c`).
The email defaults to `<agent>@sandbox.local`. An optional `userEmail` replaces it, but GitHub
credits a commit to whichever account has registered its email, so never use an address you
don't control: `claude-code@anthropic.com` showed a stranger's account as the author of every
commit. A project group overrides the prefix, for every project of it, with
`.plugins["git-workspace"].branchPrefix` in its settings (`groups/<name>.json`).

An optional `settings` list declares the agent's own variables (`CLAUDE_EFFORT`, its token) for
the web UI's settings form, as a plugin's do: see [Declaring settings](#declaring-settings).

An optional `signIn` is the command that signs the agent's CLI on the host in again, as the web
server's user: it prints a link to sign in at, then reads the code that page ends on from stdin
(`["claude", "auth", "login"]`). The driver interface runs it, and the agent's other hooks below,
for whichever driver asks (`src/interfaces/driver/host/agents.py`), from the PATH or `~/.local/bin`; the dashboard's
Agents settings offer it when the agent's `web/index.tsx` puts a `SignInRow` in its `Rows` and a
`SignIn` in its `Always`
([web/src/components/common/SignInButton.tsx](web/src/components/common/SignInButton.tsx); see
[web/src/plugins.ts](web/src/plugins.ts)'s `AgentUI`): `POST /api/agents/<name>/sign-in/start`
starts the command and answers its link (`{"url": …}`, which the page opens in a new tab),
`POST /api/agents/<name>/sign-in` with `{"code": …}` hands it the code. Both are POSTs, so the
server's Origin check stops another site from starting a sign-in (and cancelling yours).
An optional `signedIn` is a command that exits 0 while the CLI is signed in
(`["claude", "auth", "status"]`): with it, `GET /api/agents/<name>/sign-in-status` answers
`{"signedIn": …}`, the agent's row says which, and `SignIn` asks to sign in again when it is not.
An optional `after-sign-in.sh` in the agent's directory is what runs (`sh`, as the driver's
user) once a sign-in succeeded, e.g. to hand the new login to the runs still going. Claude needs
none: its runs never hold the login, the proxy reads it from your `~/.claude` on every request.
An optional `forget-run.sh` runs the same way, with `RUN_ID` set, once a run is gone for good (its
last session deleted in the web UI): it deletes what the agent keeps of the run on this machine.
Claude's and Copilot's delete the run's home copy, conversations included.
An optional `suggest` is a command, run in the agent's directory with its `system` settings as
their variables, that prints JSON: `{key: [name, ...]}`, or for a key a message saying why there
are none. A list setting whose `items` name one of its keys (`"suggest": "connectors"`) is a
checkbox per name in the settings form, ticked for those in the list (and one ticked that is no
longer there, to untick); with none of either, nothing (nor where the agent says why it lists
none) (`GET /api/agents/<name>/suggestions`; the server gives such items `suggestFrom`, that path).
Claude's is `host/routes.py --suggest`: your claude.ai connectors and your Claude config's MCP servers.
An optional `takes` lists which of the sandbox's own settings marked `agentTakes` (a role's `model`
and `effort` per project group) the agent takes: Claude's both, DeepSeek's `model`, Copilot's none.
One it does not take is refused in a role's part for a group that runs it, by run.sh and the web
server alike; those it takes reach its host stage as `AGENT_MODEL` and `AGENT_EFFORT`. An agent that
takes a model names a `models` command, run in its directory with the project group's settings as
their variables (the profile's token by name, the agent's config directory and mount) and
`SANDBOX_AUTH_FILE`: it asks the agent's API for its models with the credential the group's runs use
and prints `{"models": [{id, name}]}`, or `{"error": …}` saying why there are none, never the
credential (`GET /api/groups/<name>/models`, `src/interfaces/driver/host/agents.py`'s `models`).

Claude's `home.sh` mounts a copy of the host's `~/.claude` (or `$CLAUDE_HOME_DIR`) at
`/home/node/.claude` while `CLAUDE_HOME_MOUNT` is on (the default; `0` leaves it out, and
`CLAUDE_AUTH` is needed): the run's own, at `~/.local/state/claude-sandbox/claude-home/<RUN_ID>`,
taken afresh at every start without your projects' conversations (`/workspace`'s memory included),
and cut back to the run's conversation when it exits; deleting the run's session in the web UI
deletes it (`forget-run.sh`). **Without `.credentials.json`** (your login,
and `mcpOAuth`, your MCP servers' OAuth tokens) and without a `.claude.json` in it: nothing of the
copy goes back to yours, so hooks or settings the agent writes never run on this machine.

## Anatomy of a plugin

A plugin is a directory under `plugins/<name>/`. Every file is optional except `plugin.json`.
Each script belongs to exactly one privilege stage, and all of them are **sourced** (not
executed), so their `export`s survive into the rest of the boot sequence.

| Path | Runs as | When |
|------|---------|------|
| `plugin.json` | — | read on the host before anything else |
| `plugin.py` | you | on the host: its `register(api)` declares its host hooks (run in the run's host stage, before `docker run`, and at its end), its sources and actions (run by the [polling service](#the-polling-service), each call a process of its own) and its token providers. See [`plugin.py`](#pluginpy--the-host-side-in-python) |
| `install.sh` | root | image build, only if the plugin is enabled |
| `host.sh` | you | bash, until removed (see [Migration](#migration-to-python-host-sides)): on the host, before `docker run`. Not beside a `plugin.py` |
| `web.sh` | you | bash, until removed: on the host, a source of its own for the polling service. Not beside a `plugin.py` |
| `web/index.tsx` | your browser | the plugin's own part of the web UI, bundled with it when it is built (see [`web.sh`](#websh--web-stage-your-user)) |
| `root-init.sh` | root | in the container, for setup that needs root |
| `agent-init.sh` | `node` | in the container, just before Claude starts |
| `settings.json` | — | merged into the managed policy at boot |
| `bin/` | `node` | world-executable helpers (hook scripts, the agent stage's daemons), chmod 555 |
| `tests/` | — | the plugin's tests (`unit/`, `integration/`), run by pytest (and vitest for `web/`); kept out of the image |

A plugin's host side is either a `plugin.py` or the bash `host.sh` and `web.sh`, never both (PLG-15):
a plugin is migrated in one step. Its container side is shell either way.

Everything lands root-owned and read-only under `/opt/plugins`, so the agent does not edit its
guardrails by accident. Guardrails only: the agent can be root in its container (the `docker`
group), so nothing in the image holds against it.

### `plugin.json` — the manifest

```json
{
  "name": "netbird",
  "description": "Enrolls the container as its own NetBird peer, so the agent reaches a private mesh network without the host's peer or the NetBird PAT ever entering the sandbox.",
  "priority": 5,
  "requiredEnv": ["NB_AUTH"]
}
```

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `name` | string | — | Informational; the directory name is what actually identifies the plugin. |
| `description` | string | — | Informational. |
| `priority` | number | `50` | Ordering for *all* stages. Lower runs first; ties break alphabetically. Auth (10) before workspace (20) before guards (30) before launch wrappers (40). |
| `enabledBy` | string | `"switch"` | What runs it: `"switch"`, the project's `.plugins["<name>"].enabled`; `"settings"`, any of its settings set, in whichever file (no switch; an `enabled` is refused). |
| `requiredAgent` | string | — | Agent this plugin only makes sense for (`claude`, `copilot`, …). Under any other agent the plugin is skipped silently, even if it is enabled. Omit for agent-agnostic plugins. |
| `requiredEnv` | string[] | `[]` | Variables of its declared settings that must be non-empty while this plugin is enabled (the form marks those settings required). |
| `sibling` | bool | `false` | What its host.sh hands the sandbox (or, through `sibling_pass`, siblings alone) and its container stages fit any container of the run's own beside the sandbox too, which then takes them; see [Sibling plugins](#sibling-plugins). |
| `scope` | string | `"project"` | The layer its switch (`enabled`) and its settings are made on: `system` or `project` (`group`: a setting a project group shares with every project of it, such as git-workspace's branch prefix, commit author and branch guard; `role`: one a role sets per project group, token-auth's tokens). See [Declaring settings](#declaring-settings). |
| `title` | string | — | Its readable name (`"CA certificates"`), which titles its section in the settings form, or heads its settings in a section the sandbox defines. Required. |
| `section` | string | its `title` | Where the settings form shows its switch and settings: a section the sandbox defines, by key (`"agent"`), else its own, titled so. |
| `settings` | object[] | `[]` | The settings this plugin reads, for the web UI's settings form. See [Declaring settings](#declaring-settings). |
| `demo` | string[] | `[]` | The settings of its own that, all on in the run's configuration (set, else their default, and not false), give a run whose role has `demo` on a demo (DEV-74; dev-server's `run`, `command` and `port`). The core works it out before the run starts, for the branch's demo lock, and hands every stage the answer (`SANDBOX_DEMO`). |
| `authTypes` | object | `{}` | The types of [authentication](REQUIREMENTS.md#authentications) its settings take, each with what it holds: `{"<type>": {"required": [...], "optional": [...], "secrets": [...]}}`. |
| `retired` | string[] | `[]` | Settings it had and no longer reads: left in this machine's `settings.json`, they are neither refused nor taken (GH-20: token-auth's `resolveRole`, github's now). Any other key no owner declares is refused as ever. |

Validation (`requiredEnv`) runs on the host **before** the image is built, so misconfiguration
fails fast and cheaply. A manifest names no other plugin: there is no `requires`, `provides` or
`conflicts` (see [Architectural requirements](#architectural-requirements)).

### Sibling plugins

A plugin may start a container of the run's own beside the sandbox (`dev-server`'s demo
container) without knowing which other plugins it should take from, and they need not know it.
The host stage keeps which `SANDBOX_SPEC` entries each plugin's `host.sh` added. `plugin_siblings` lists
the enabled plugins whose manifest says `"sibling": true` (and whose host stage ran already: a lower
priority), and `plugin_spec <plugin>...` puts their entries into `PLUGIN_SPEC` (`sandbox_docker spec`
makes them `sandbox.create`'s fields). A plugin hands a sibling something other than the sandbox
with `sibling_pass <pass_ helper> ARG...`: what goes through it reaches siblings alone, and once a
plugin calls it (with no arguments: to hand them nothing) a sibling takes only that, not a copy of
its sandbox entries; `upstream-proxy` hands each its own routes this way (the core's
`credential_proxy_serve` does it for a plugin). The
container runs their `root-init.sh` and `agent-init.sh` itself, and the credential proxy's forwarder, from the plugin interface
(`/usr/local/lib/sandbox/interfaces/plugin/container/plugins.sh`) with `ENABLED_PLUGINS` set to them. Declare `sibling` only for what any such container may have:
`upstream-proxy` (sockets, no secret), `ca-certs` and `permissions` (the demo runs the agent's code,
with what the agent may do: its sudo, Docker and KVM). The agent's home is offered
apart: an agent's `home.sh` runs before every plugin's host stage, and what it adds to
`SANDBOX_SPEC` is kept by the agent service in `AGENT_HOME_SPEC` (the run's copy of `~/.claude`, without its credentials,
or of `~/.copilot`, without its login). `dev-server`'s demo takes it only with `.agentHome` true.

### Declaring settings

Every setting a project can make in its file is declared by its owner — a plugin
in its `plugin.json`, an agent in its `agent.json`, the sandbox itself in
[src/interfaces/driver/host/kernel.json](src/interfaces/driver/host/kernel.json) — as a `settings` list. It sits with its owner in the file:
the sandbox's at the top (`"roleTargetBranch": false`), an agent's under `.agents["<agent>"]`, a
plugin's in its own section, `.plugins["<plugin>"]`. The web UI draws its settings form from
these, and the web server (`drivers/web/domain/projects.py`) checks values against them before it writes the file.

```json
"settings": [
  { "key": "branchPrefix", "scope": "group", "type": "string", "label": "Branch prefix",
    "description": "Leading segment of each run's branch.", "placeholder": "claude-code" },
  { "key": "homeMount", "env": "CLAUDE_HOME_MOUNT", "type": "boolean", "label": "Mount ~/.claude", "default": true }
]
```

#### Layers: the system, its project groups, the projects and the roles

A plugin or an agent exposes each of its settings on a layer, its `scope` (on the setting, else on
the manifest, else `project`), and the setting is made in that layer's file and nowhere else:

| Layer | `scope` | File | For |
|-------|---------|------|-----|
| Machine-wide | `system` | `~/.config/claude-sandbox/settings.json` (the menu's **General**, **Agents** and **Projects**) | what concerns every sandbox on this machine: the project groups (`"groups"`), an agent's config directory and whether it is mounted, its profiles (`.agents["<agent>"].profiles`: each a `name` and the agent's token and version; Claude's environment variables, DeepSeek's API URL too); the CA certificates; the role an issue's Resolve runs as (github's `resolveRole`) |
| Per project group | `group` | `~/.config/claude-sandbox/groups/<name>.json` (a group's row in the menu's **Projects**; optional) | what every project of the group, and the group's own run, shares: which agent runs and with which of its profiles (the sandbox's own `agent`, `agentProfile`), who works on the repo (git-workspace's `branchPrefix`, `userName`, `userEmail`, `branchGuard`), whether the github plugin runs (its switch), and the tokens of what runs without a role, the polling service's sources (token-auth's `pollTokens`) |
| Per project | `project` | `~/.config/claude-sandbox/projects/<name>.json` (a project's gear) | everything else: its group (`"group"`, one of the system's, required), its repo, what it may do (sudo), its Node and setup, its dev server, its routes, where its notifications go |
| Per role and group | `role` | a role in `~/.config/claude-sandbox/roles.json` (the menu's **Roles**) | for each project group, in the project file's shape: its authentication methods (token-auth's `tokens`) and where its work lands and on what (the sandbox's own `targetBranch`, `model` and `effort`, at the top of a group's part): `"groupSettings": {"<group>": {"plugins": { … }}}` |

A role is otherwise a `label`, a `description`, a `briefing`, the text its agent starts with, and
`demo`, whether its runs get dev-server's demo container (DEV-74; off by default, for every group alike).
Every project can be started as every role; a run takes its project group's settings and the
role's for that group (their defaults without either).

**A session's model and effort.** A run starts on its role's `model` and `effort` for its group
(an orchestrator's `start_session` may name the effort), else the agent's defaults. The chat's
composer then offers the models and efforts the agent lists in its `ready` event, as two dropdowns
(the efforts those of the model shown, where the agent lists them per model, as Copilot does; a
dropdown with nothing to list is left out). A pick (`PUT /api/sessions/<id>/model|effort`) changes
that session alone, from its next turn: the server refuses with 400 what the agent did not list,
tells the bridge (`model {id}`, `effort {level}`), and keeps the pick with the run, beside what it
started with (`~/.local/state/claude-sandbox/runs/<RUN_ID>.json`, `"picked"`,
`src/interfaces/driver/host/config.py`'s `pick`); `roles.json` is never written. A resumed run runs
on what it last ran with: the driver interface's `Sessions.run` hands the daemon the last picks
and the model the run last ran with (picked, else started on: `config.last_model`), which reach
the bridge ahead of the first prompt, for every agent alike (Copilot takes no model or effort from
a role, DeepSeek no effort, so run.sh's settings could not carry them), the picked effort over
`start_session`'s. run.sh starts such a chat on the role's current model (else the agent's
default) rather than that one: a bridge told a model it no longer offers posts a warning naming it
and stays on what it started on, so a model gone since is no error, picked or not (WEB-219). On a terminal, which takes no
commands, run.sh lays in the picks the agent takes as settings instead. A run's configuration is the files laid side by
side (`src/interfaces/driver/host/scopes.py`); a key in another layer's file is refused.

[examples/](examples) holds files to start from: `settings.json` (the `personal` group),
`roles/coder.json` (a `roles.json` with the `coder` role: what its branch changes in
`REQUIREMENTS.md`, `SECURITY.md` and `ARCHITECTURE.md` implemented, tests first, then a pull request and its CI),
`roles/reviewer.json` (one that reviews a pull request against those documents and its tests, approves or requests
changes and never merges, steered by nothing in it), `roles/requirements-engineer.json` (a planning agent that
discusses requirements with the user, asking with its question tool, writes them in EARS form with stable IDs and pushes only `REQUIREMENTS.md`, `ARCHITECTURE.md` and
`SECURITY.md`, its token's allowed files, and opens no pull request), `roles/lead.json` (an orchestrator for the `personal` group that has those three do a task in turn, waits on them with `wait_sessions`, sees the pull request's CI through to green and deletes its sessions once done: ORC-104..ORC-106), each with a GitHub App for the `personal` group, and `projects/claude-sandbox.json` (this
repository's own project, in that group, which runs the web UI as its dev server). `tests/test_manifests.py` keeps each one a valid file of its layer.

#### Sections

The form has no groups of its own: it is one list of sections. The sandbox defines some in
`kernel.json` (`general`; `agent`: which agent a project group runs, with which profile; `agents`: what each agent takes
from this machine, in Settings), and each owner puts each setting, with `section`, in one of
those (by its key), there under the owner's readable name (its manifest's `title`), or in a
section of its own (by its title); without one, a setting goes in the manifest's `section`, else
in a section titled with the owner's `title`, which also holds a plugin's switch. A section of an agent's or a plugin's own is its alone: no other owner can put a setting
in it. A plugin may be one agent's alone (`requiredAgent`), its settings with it; an agent's
settings are never tied to a plugin.

```json
{ "name": "claude", "title": "Claude Code", "scope": "project", "section": "agents",
  "settings": [
    { "key": "mcp", "scope": "role", "section": "agent", "type": "object" },
    { "key": "homeDir", "scope": "system", "type": "path" }
  ] }
```

Each entry names its `key` in its owner's section. A plugin's stages read it there with
`plugin_config`; with `env`, `run.sh` hands every stage its value as that variable too
(`$CLAUDE_HOME_MOUNT`, a switch as `1`/`0`), which is how the agents, the sandbox's own
settings and most plugins read theirs. The rest:

| Key | Meaning |
|-----|---------|
| `type` | `boolean` (a switch), `string`, `path` (a text field), `text` (several lines), `integer` (with optional `min`/`max`), `enum` (a dropdown of `choices`), `role` (a role's name: a dropdown of `roles.json`'s roles, the one being edited left out; one `roles.json` lacks is refused on save), `list` (of `items`, itself a type: a list of enums or of roles is a set of checkboxes, the roles all but the one being edited), `map` (name → value pairs, each value one of `choices` where it has some), `object` (its own `fields`), `json` (anything, edited as JSON), `auth` (the name of one of your [authentications](REQUIREMENTS.md#authentications) of the type(s) its `auth` names: a dropdown of those configured, see there) |
| `label`, `description` | What the form shows. |
| `default` | What applies while it is unset; shown as the placeholder or the switch's resting state; on a list of checkboxes, `"all"`: every box shown ticked. Informational: the owner still applies its own default. |
| `placeholder` | An example value, for settings without a fixed default. |
| `control` | A plugin's: the control its page code draws for the setting (its `web/index.tsx`'s `controls`, by this name) instead of its type's; the server still checks the value against its type. token-auth draws a github-app token's `permissions` so. |
| `withoutRole` | On a list setting declaring `kinds` (AUTH-18): `true`, its entries fill their kinds' variables only where the configuration has no role (the polling service's), and a list without it only where it has one, so a run never takes them and a view never takes a role's. token-auth's `pollTokens` is one (TOK-54, TOK-55). |
| `drawnBy` | Inside an object: the sibling field whose `control` draws this one too (token-auth's `allowedPaths`, under contents); the form draws it nowhere else. |
| `required` | The value must be set (inside an `object`; a plugin's `requiredEnv` is marked as well). |
| `pattern` | A regular expression a string must match whole. |
| `monospace` | Draw the field in a fixed-width font (commands, paths). |
| `when` | Inside an `object`: show (and check) the field only while a sibling has one of these values, e.g. `{"type": ["header", "bearer"]}`. |
| `title` | On a list's `object` items: the field whose value titles each item. |
| `scope` | The layer it is made on: `system`, `group`, `project` or `role` (default: its manifest's). |
| `section` | Where the form shows it: a section the sandbox defines (its key), else one of its owner's own (its title). Default: its manifest's. |

A plugin's manifest may name a `suggest` program (relative to its directory) for its controls: the
web UI server (`POST /api/plugins/<name>/suggestions`, `src/interfaces/driver/host/suggest.py`) runs it
on this machine with `{group, repos, value}` on stdin (the project group the settings are made for,
the repo of each of its projects, the control's value, saved or not) and, where the value is an
entry of a `kinds` list, its authentication filled in as for a run; the JSON object it prints is the
answer, what kept it from answering said in it. token-auth's lists the permissions the GitHub App's
installations on the group's repos accepted, with the App's key, which never leaves this machine.

`tests/test_manifests.py` keeps the declarations sound: every setting has a key, unique to its
owner, no two owners read the same variable, and no owner shows a setting in another's section.

### `plugin.py` — the host side in Python

A plugin's host side is Python: `plugin.py`, whose `register(api)` says what the plugin does on
the host and does nothing itself (it may run in a run's host stage, in a job of the polling
service, or both). What it registers is all the core takes of the plugin (PLG-14):

```python
# plugins/<name>/plugin.py: run on the host, as you
def register(api):
    api.on_start(start)                    # the run's host stage, in priority order (host.sh's place)
    api.after_host_stages(settle)          # once every host stage is done, before the build
    api.on_exit(tidy)                      # once the run's container is gone
    api.source("pulls", 60, pulls, timeout=30)   # polled for the project's view: every 2..3600 s
    api.action("close-pr", close_pr)       # an item's on_delete, once the page's user said yes
    api.tie('if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end')
    api.map(".")                           # a jq filter over lower-priority plugins' items
    api.command("changes", ["host/changes.py"])   # web_command, web_server, web_on_status alike:
    api.server(["host/vscode.py"])                # declarations the view carries to the web UI
    api.on_status(["host/notify.py"])
    api.provide_token("github-app", mint)  # the token interface: token-auth alone does this

def start(run):
    host = run.config(".host", "github.com")     # plugin_config: this plugin's section
    run.pass_value("GH_HOST", host)              # every pass_* of host.sh, the same entries
    run.register_credential("github-token", 2400, lambda: run.token("github-app", "repo"))

def pulls(view):                           # view: the project's configuration without a role
    token = view.token("github-app")       # None: no enabled provider (PLG-35); view.note says why
    return {"run_items": [...], "notes": [...]}   # lists, run_items, session_items, live, branches, branches_error, notes, on_status

def close_pr(view, arg):                   # arg is data: a pull request's number, checked here
    ...                                    # returns nothing, or raises with what failed
```

**The run's context** (`run`, handed to `on_start`, `after_host_stages` and `on_exit` hooks) has
every helper a `host.sh` has, with the same effect (PLG-21): `pass_env`, `pass_value`,
`pass_mount`, `pass_feature`, `pass_port`, `pass_build_arg`, `sibling_pass`, `plugin_siblings`,
`plugin_spec`, `agent_home_spec` (the agent service's `AGENT_HOME_SPEC`), `workspace_mirror`, `sandbox_docker`, `register_credential`,
`credential_proxy_serve`, `delegation_serve`, `agent_auth_provide`, `config` (`plugin_config`), `die`;
`run.env` is the stage's environment as a `host.sh` has it, of which a plugin reads what the core
hands every stage, its own declared variables and the machine's (`tests/test_architecture.py`), and
`run.token(type, which)` asks the token interface. They are thin over the sandbox service's
stage helpers (`spec.py`, beside `spec.sh`): one spec, whichever language added an entry.

**The host stage** is one process per run (the run's own, which holds the sandbox service's
`stage.py`), alive until the container is gone. It imports every enabled `plugin.py` (its
`register(api)`, before the stage starts) and runs the host stages in priority order (ties by name),
whichever the language (PLG-18): `stage.sh`'s one bash goes through the plugins as it always did
(`plugins_host_stage`), sourcing a `host.sh`, and for a `plugin.py` asking `stage.py` to run its
`on_start` hooks in-process (a callback, `host:<plugin>`), the plugin the spec's owner meanwhile. A
hook's helpers run `spec.sh`'s in that bash (`stage.py` and `spec.sh` talk in NUL-separated
records): the one spec stays the bash's, its checks and refusals the same. `after_host_stages` and
`on_exit` hooks of both kinds are kept in the bash's lists, a Python one as a callback, so they run
in the order they were registered (PLG-19, PLG-20); a Python exit hook the bash never got to run (it
was killed) `stage.py` runs itself. The reverse does not hold: a Python exit hook runs in the run's
process, so it runs when the run ends, fails or is interrupted (SIGINT, SIGTERM, SIGHUP, on which
`runs.py` lets the stage finish), but not where that process is killed with SIGKILL, which nothing
catches (netbird's teardown, NB-05). An exception or `die` in a hook stops the run, naming the plugin
(PLG-22). A run's plugins share that process as `host.sh` files share one shell (SEC-29): no
boundary between them, and none between runs, which never share it.

**The view's context** (`view`, handed to sources and actions) is the project's configuration
without a role (the system's, the group's, the project's: POLL-04): `view.config`, `view.env` (as
`run.env`, without a run: no `RUN_ID`), `view.repo` (the core's `REPO_URL`), `view.token(type)`
and `view.note(text)`. A source returns its part of the view, in the shape `web.sh`'s calls build
(PLG-23); its interval (2 to 3600 s, PLG-24) is `web_poll`'s successor, its timeout 1 to 120 s,
default 30 s (PLG-25). A source of what comes and goes within seconds (dev-server's demo, gcp-vm's
VM) returns `live` items, each with its `run_id`, and asks for a short interval (2 s). A status
command that depends on the project's configuration, which `register(api)` never sees (agent-status's
webhook), is a source's too: its part's `on_status` (an argv, as `api.on_status` takes it), the
plugin's own, as a `web.sh`'s `web_on_status` was (PLG-23). A plugin that declares one with
`api.on_status` keeps that one: a source's is left out, with a note naming the plugin and the
source (PLG-40). An action
succeeds by returning; what it raises is the message the page shows (PLG-28).

**Tie and map** are jq filters, as `web_tie_items` and `web_map_items` take, but applied by the
composer of the view, not in the plugin's process: once every source's last result is in, in
plugin priority order, each to the items (and, a tie, the branches) of the plugins of a lower
priority alone (PLG-29..PLG-31). A bash `web.sh`'s `web_tie_items` and `web_map_items` are recorded
the same way rather than applied in its shell, so bash and Python plugins tie each other's items.

A `plugin.py` imports no other plugin's code and reads no other plugin's settings or files
(`tests/test_architecture.py`, as for the bash files); it may use the services' Python as a
`host.sh` uses their shell (`services.sandbox.host.docker`, the agent service).

### `install.sh` — build stage (root)

A plain `#!/bin/sh` script run by `RUN` in the Dockerfile, once per image build, only when the
plugin appears in `ENABLED_PLUGINS`. No plugin variables are available here — the build arg is
the only input. Use it to install packages the plugin needs and nothing else. Every plugin's runs in one layer;
project-setup's alone runs in two of its own, `install.sh tools` (its heavy recipes, Chromium and
Playwright, keyed on `BUILD_TOOLS` alone so most projects share it) before that layer and
`install.sh extras` (the project's Node and packages) after it, so a project's own packages or
plugin mix never rebuild the recipes:

```sh
#!/bin/sh
set -eu
python3 -m venv /opt/mytool
/opt/mytool/bin/pip install --no-cache-dir mytool
ln -sf /opt/mytool/bin/mytool /usr/local/bin/mytool
```

Install outside `/workspace` and prefer isolated locations (a venv, `/opt/<name>`) so plugins
can't perturb each other.

### `host.sh` — host stage (your user)

Bash, until removed ([Migration](#migration-to-python-host-sides)); a `plugin.py`'s `on_start` is
its successor, with the same helpers. Sourced in bash (`src/interfaces/driver/host/stage.sh`, which `run.sh` starts once it has resolved the run) with
your environment and the project's settings as their variables (your environment never sets
one of those). Every enabled plugin's `host.sh`
and then the agent's are sourced into that one shell: a variable one sets would be seen by the next,
which is why reading another plugin's is [refused](#layers) (what several need is the core's),
and what one exports reaches `docker` too. The shell lives until the container is gone, which is
when the `on_exit` hooks run. This is where long-lived credentials are read; they must never be
handed to the container verbatim.

Available context:

| Variable | Meaning |
|----------|---------|
| `$PLUGIN_NAME` | this plugin's directory name |
| `$PLUGIN_DIR` | absolute path to `plugins/<name>` on the host |
| `$ENABLED_PLUGINS` | space-separated, priority-ordered list of enabled plugins |
| the declared settings | exported by `run.sh` from the project's file, each as its `env` |

Available helpers:

| Helper | Effect |
|--------|--------|
| `pass_env VAR...` | hands the container each var that is set and non-empty as its environment; silently skips the rest |
| `pass_value NAME VALUE` | the same for a value the host computed (e.g. a file's contents) |
| `pass_mount HOST_PATH CONTAINER_PATH [ro\|rw]` | mounts the host path; aborts if it does not exist. Where the [Docker broker](#the-docker-broker) runs it must be yours, under your home, `/tmp`, `/var/tmp` or `/run/user/<uid>`, with no symlink on the way |
| `pass_feature NAME` | what the container may do beyond the ordinary, from a closed list: `tun` (a tun device and `NET_ADMIN`, netbird's), `net_admin`, `kvm` (`/dev/kvm`), `sysbox` (the Sysbox runtime) |
| `pass_port CONTAINER_PORT [HOST_PORT] [HOST_IP]` | publishes a port on this machine (`127.0.0.1`, a port Docker picks, by default; a host port 1024 or above) |
| `workspace_mirror` | mirrors the container's `/workspace` into `~/.agent-workspaces/<repo>-<date>-<RUN_ID>` on this machine (made empty, mounted, removed with the run, even what the agent's containers wrote there as another user) and sets `WORKSPACE_MIRROR` to it. The first host.sh to call it makes it, every later one gets the same: no plugin needs another for it |
| `sandbox_docker OP [JSON\|-]` | the host's Docker, through the broker where there is one: an op of the [sandbox API](#the-docker-broker), its result as JSON (`sandbox_docker run JSON`: create and start; `sandbox_docker spec ENTRY…`: what the helpers above collected, as `sandbox.create`'s fields). `-` reads the JSON (`spec -`: the entries, NUL-separated) from stdin: pass anything holding an env value that way, never as an argument, which every user on the machine can read |
| `sibling_pass [HELPER ARG...]` | runs one of the `pass_` helpers above for the run's [sibling containers](#sibling-plugins) (dev-server's demo) instead of the sandbox; once called, siblings take only what came this way from the plugin, not a copy of its sandbox entries |
| `after_host_stages FUNCTION` | runs the shell function `FUNCTION` once every host stage (every plugin's, then the agent's) is done, before the build: for what must see the whole spec settled, as the credentials service's first mint |
| `register_credential NAME INTERVAL FUNCTION` | the [credentials service](REQUIREMENTS.md#token-auth): what `FUNCTION` prints is minted once every host stage is done, mounted read-only at `/run/credentials/NAME` and refreshed every `INTERVAL` seconds for the life of the run |
| `credential_proxy_serve NAME ROUTES_JSON` | the [credential proxy](#the-credential-proxy): routes whose credentials stay on the host |
| `agent_auth_provide` | the agent service: tells the agent's host stage that this plugin supplies its credentials, so the agent's own token is no longer required |
| `die MESSAGE` | prints the message and aborts the run |
| `plugin_config FILTER [DEFAULT]` | a scalar from this plugin's section of the project config file (see below) |
| `plugin_config_json FILTER [DEFAULT]` | the same, as raw JSON, for objects and arrays |

Recognised output:

| Variable | Effect |
|----------|--------|
| `SANDBOX_SPEC` | the array the helpers append to: typed entries (`env:NAME=VALUE`, `mount:ro\|rw:TARGET:SOURCE`, `feature:NAME`, `port:CONTAINER:HOST_PORT:HOST_IP`), never `docker run` flags |

```sh
# shellcheck shell=bash
# GH_APP_ID and GH_PRIVATE_KEY_FILE are filled from the authentication GH_AUTH names.
[ -f "$GH_PRIVATE_KEY_FILE" ] || die "my-plugin: the App has no private key yet: upload it in the sandbox settings."
pass_value GH_HOST "${GH_HOST:-github.com}"

# REPO_URL is the core's: the project's git URL, or its checkout's origin.
pass_value MY_REPO "$("$PLUGIN_DIR/host/repo-name.py" "$REPO_URL")"

# A token for it, minted on the host and refreshed for the life of the run (/run/credentials/my-token).
MY_PLUGIN_DIR=$PLUGIN_DIR   # $PLUGIN_DIR is gone by the time the function runs
my_plugin_mint() { "$MY_PLUGIN_DIR/host/mint.py" "$REPO_URL"; }
register_credential my-token 2400 my_plugin_mint
```

Validation that can be done here should be done here: it runs before the build.

#### Short-lived credentials

A token derived from something long-lived — an App private key, your own cloud login — is
token-auth's to mint, never another plugin's: it is minted on the host, never in the container, and
the container reads it under `/run/credentials`. A plugin that needs one asks the
[token interface](#the-token-interface) for it, naming no plugin, and goes on without one where no
enabled plugin provides it. See [Tokens](REQUIREMENTS.md#token-auth).

#### The token interface

The credentials service's `tokens.py` (layer 3) relates a plugin that mints tokens to one that
needs them, without either naming the other (PLG-33):

- a **provider** registers itself for an authentication type in its `register(api)`:
  `api.provide_token("github-app", mint)`. token-auth is the provider of `github-app` and
  `gcp-service-account`. `mint(request)` gets the configuration the request is made in, the
  core's `REPO_URL` and `which` (`"repo"`: the repo's token; `"all"`: every repo of the App,
  read-only plus issues; `"granted"`: what the repo's token is granted, for a briefing; `"host"`:
  the host its tokens are for, github.com or a GitHub Enterprise Server's, minting nothing) and returns
  the token alone, never the authentication it is minted from (TOK-59). A provider declares which of
  these it answers, `api.provide_token(type, mint, answers=…)` (`"repo"` alone unless it says more:
  token-auth's `github-app` all four, its `gcp-service-account` `"repo"`); the core asks it nothing
  else (another is none of its), and refuses an answer to `"host"` that is not a host name, so no
  token ever takes a host's place (github hands the container its host as a plain variable).
  A `"host"` answer must be a DNS host name (with a port, where it needs one), not an IP address:
  a GitHub Enterprise Server reached by its IP address alone is refused its host request;
- a **consumer** asks `run.token(type, which)` in a run's hooks (usually inside a
  `register_credential` function, so the first mint and every refresh ask again) or
  `view.token(type)` in a source or action. Before it registers a credential, a run's consumer
  asks `run.has_token(type)`, which mints nothing: a provider may say so with
  `api.provide_token(type, mint, gives)` (`gives(request)`: whether it would answer, token-auth's
  by the configuration's entry of that kind), and `mint` returns None where it gives none of that
  type in the request's configuration. `view.token(type, note=False)` leaves the note to another
  source of the plugin's (github's `pulls` says it once for its three sources).

Only a provider enabled in the configuration the request is made in answers (PLG-34): a run's
(token-auth, enabled by its role's `tokens`) or the project's without a role (token-auth, enabled by
its group's `pollTokens`, TOK-54). token-auth answers a run from its role's entry (its `access`,
`permissions`, `allowedPaths`: TOK-35..TOK-40) and a configuration without a role from `pollTokens`,
never the one from the other (TOK-55); a `pollTokens` github-app entry's permissions are its own
`access`/`permissions`, default `write`, as a role's (TOK-56). It keeps a role-less token 40 minutes
in `~/.cache/claude-sandbox/token-auth` (0700, files 0600; TOK-58), as the dashboard's has been kept.
**The configuration without a role** has one API, the driver interface's: `load_project(env,
without_role=True)` (`config.py`) loads the system's, the group's and the project's settings and
takes no role, and its `Project.without_role` is what makes `apply_settings` fill a `withoutRole`
list's kinds (token-auth's `pollTokens`) and `plugins.resolve` enable a plugin by one, and never by a
role's list (AUTH-18, PLG-05, TOK-55). What describes a project's view (the polling service's jobs,
the driver interface's `views.py`) loads it so, then builds the view's
token interface from the plugins enabled there, `tokens_of(loaded, root, env, without_role=True)`
(`api.py`, through `runs.view_plugin`), and hands it to every source and action (`view_env`): a required argument, which refuses
a run's interface or none, so no view is left with a silent "no token". A run's is `host_callbacks`'s,
`tokens_of(..., without_role=False)`.

No enabled provider: the answer is none, with why (PLG-35, PLG-36), and the consumer goes on without
(github: a note on the project, GH-21; no `gh` login in a run, GH-11). The run's token reaches the
container only as the consumer registers it (`register_credential`, mounted at `/run/credentials`):
github registers `github-token`, `github-token-all` and `github-permissions` (GH-03); a role-less
token never enters a container (GH-22).

### `web.sh` — web stage (your user)

Bash, until removed ([Migration](#migration-to-python-host-sides)); a `plugin.py`'s sources,
actions, `tie`/`map` and declarations are its successor, and the calls below say what their results
mean. A bash plugin's `web.sh` is a source of its own for the [polling service](#the-polling-service),
named `web.sh`: sourced alone in a shell of its own, its interval its `web_poll` (else 300 s), with
the project's configuration without a role, and nothing validated, built or started, so keep it
quick and never `die` over something a run would need. Its `web_tie_items` and `web_map_items` are
recorded as filters, which the view's composer applies (PLG-31); its on_delete actions run as the
polling service's `action`, with `WEB_ACTION` and `WEB_ACTION_ARG` set (`web_action_done` says it
succeeded). The web UI itself knows nothing about any plugin: it draws what these describe. Beside
them, the view says the project's agent, its plugins and its repo (the core's `REPO_URL`), which
Resolve names to a project group's run (WEB-182).

The page has two places for what a plugin shows: **sections** of the project's panel (pull
requests, issues, …) and a **session's window**, where an item is a small
button with its status mark and `ref` that opens its `url` in a tab of its own (a run's pull
request, with its CI). An item is `{title, url}` plus optional `ref` (a short id shown first,
`#12`), `note` (`Draft`), `status` (`ok`, `fail` or `pending`: a mark before it, e.g. CI) with its
`status_text`, `icon` (one of the page's, drawn before the `ref`: `vm`; one it lacks, none), and
any field a later plugin may read.

| Call | Puts on the page |
|------|------------------|
| `web_list TITLE JSON_ARRAY` | a section of items; an item's `start` (`{label, task, role?}`) is a button starting a session on `task`, e.g. an issue's Resolve: as `role` where it names one (github's issues carry its `resolveRole`), else as the role the user picks in a prompt (none with one role or none, WEB-177..WEB-179); a `role` that `roles.json` lacks starts nothing (WEB-180); a role that is an orchestrator for the project's group starts a new run of the group instead, its first message the project's name and repo before `task` (WEB-181, WEB-182) |
| `web_run_items JSON_ARRAY` | items shown only for the run a later plugin ties them to (`web_tie_items`): on that run's session row while one is listed (an item with a `branch`, a pull request's head, on that branch's heading in running now instead while the run runs, WEB-163), and an item with a `branch` also on the row of every other listed ended run working on that branch (WEB-161); with no run on it listed, an item naming a `section` (`Pull requests`, for a run's open one) shows under that title on the project's panel with a **Resume** button, any other nowhere. An item's `on_delete` (`{ask, action, arg}`) offers to tidy it up when its run's session is deleted (close the pull request) |
| `web_session_item RUN_ID JSON_ITEM` | an item on that run's session row, shown while the page lists a session of the run |
| `web_tie_items JQ_FILTER` | (recorded; the composer applies it) hands the items and branches of the plugins of a lower `priority` to the run the filter names for each (a RUN_ID; `null` or `""` leaves the item be): such an item moves onto that run's session row while one is listed, else stays in its section with a **Resume** button. An item with a `branch` (tied or not) shows on the row of every listed ended run working on that branch, its run's own or the one it was started on, and on that branch's heading in running now, and leaves its section while any listed run works on it (WEB-161, WEB-162, WEB-163) |
| `web_map_items JQ_FILTER` | (recorded; the composer applies it) rewrites every item of the plugins of a lower `priority` |
| `web_live_items FILE` | (bash only; a `plugin.py` returns `live` items from a source with a short interval instead) items from a JSON array in FILE, each with its `run_id`, on the row of that run's running session (on the dashboard, a demo's, an item with `demo` true, on its branch's heading instead: WEB-229); the server re-reads the file on every poll, so it suits what comes and goes within seconds (a run's demo server, see [Dev server](REQUIREMENTS.md#dev-server)); `{host}` in a `url` stands for the host name the page was opened by, `{hostport}` for that with its port; an item with a `port` and an `upstream` (`[address, port]` on this machine) is what the web UI's subdomain `<RUN_ID>-<port>.<host>` relays to |
| `web_note TEXT` | one line saying why there is nothing to list |
| `web_branches JSON_ARRAY` | the project's remote branches, each `{branch, date}` (its last commit's time), for the start box to put a session on; `web_tie_items` ties them to runs too, so a branch shows the session that pushed it |
| `web_branches_failed TEXT` | why the branches could not be listed, which the start box says |
| `web_poll SECONDS` | nothing: the interval of this `web.sh` as a source of the polling service (2 to 3600 s; else 300 s); a `plugin.py`'s source names its own |
| `web_on_status CMD [ARG]…` | nothing: a command the server runs on this machine each time one of the project's sessions changes status as its dot shows it (idle with background tasks running counts as working), with `{project, run_id, session, url, status, before}` as JSON on stdin; `url` is the session's page, a status is `starting`, `working`, `idle`, `question` or `null` once it ended (agent-status posts its webhook from it) |
| `web_command NAME CMD [ARG]…` | a command the server runs in a run's checkout (its mirror, where a host.sh asked for one: `workspace_mirror`; none, nothing runs), with the run's id in `WEB_RUN_ID`, when the plugin's page code asks (`GET /api/sessions/<id>/plugins/<plugin>/commands/<NAME>[?arg=<value>]`); the page's `arg` comes last, as one argument in place of a last declared `{arg}`, which only a command that takes one declares (the server refuses an `arg` to a command without it, and runs none with it but no `arg`), and is data, never a flag or shell text the command interprets; the JSON it prints is the answer. The checkout is the agent's, `.git/config` included: run git there through `docker exec … sandbox-$WEB_RUN_ID`, never on this machine |
| `web_server CMD [ARG]…` | an HTTP server of the plugin's for a run, started on the first request under `/plugins/<plugin>/<run id>/` and handed every such request (WebSockets too), behind the web UI's own guard; one for each run (`$WEB_RUN_ID`), listening on the unix socket `$WEB_SOCKET` under the base path `$WEB_BASE`. Deleting the run's last session stops it and runs `CMD` once more with `WEB_DELETE=1`, to remove what it kept for the run |

Anything else a plugin draws itself, in `plugins/<name>/web/index.tsx`: React, typechecked and
bundled with the page, reaching the page's own modules as `@ui/…`. Its default export fills the
places [`web/src/plugins.ts`](web/src/plugins.ts) offers (on a session's chat page: beside its
state, with its buttons, a side panel, and in place of the chat, for one plugin at a time), and it is drawn only for projects that enable the
plugin. git-workspace lists a run's changed files that way (`api.command("changes", …)`) and gives one file's diff (`api.command("diff", [… "{arg}"])`, the path as its `arg`, refused unless it is one of the changed files), and
vs-code opens its checkout in VS Code (`api.server`).

```python
# plugins/github/plugin.py's "pulls" source lists the pull requests, with their CI and `branch`;
# plugins/git-workspace/plugin.py, which owns the branch naming, ties its own to their runs:
api.tie('if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end')
```

A project is polled whether or not a page is open (POLL-03), so a pull request's CI turning green
is noticed without a webhook having to reach a server behind a VPN.

### `root-init.sh` — root stage (in the container)

Sourced by the boot's root stage (`entrypoint.sh`, through the plugin interface) as root, in POSIX `sh`, for setup that needs root: a trust store, a
daemon, packages, a device's group. Not a boundary: the agent can be root in its container, so
whatever enters the container — netbird's setup key, say — is the agent's. Anything derived from a
long-lived credential is minted on the host instead (token-auth's tokens). Anything you `export`
survives the `setpriv` handoff to `node`.

Context: `$PLUGIN_NAME`, `$PLUGIN_DIR` (`/opt/plugins/<name>`), `$ENABLED_PLUGINS`, `$RUN_ID`,
`$RESUME`, plus every `-e` var the host stage passed in.

```sh
# shellcheck shell=sh
netbird up --setup-key "$NB_SETUP_KEY" ...
unset NB_SETUP_KEY   # out of the agent's environment, so it is not printed by mistake
```

### `agent-init.sh` — agent stage (`node`)

Sourced by the boot's agent stage (`agent-setup.sh`, through the plugin interface) as the agent user, in POSIX `sh`, after the agent seeded its own
config. Use it for authentication with short-lived tokens, the helpers the agent's tools talk to
(token-auth's metadata server), provisioning
`/workspace`, and briefing the agent.

Context: `$PLUGIN_NAME`, `$PLUGIN_DIR`, `$ENABLED_PLUGINS`, `$RUN_ID`, `$RESUME`, `$HOME`
(`/home/node`), plus anything the root stage exported. The agent itself is out of reach: a plugin
reads none of its files (`agent_identity` says who it is), and what it has for it goes through the
agent service.

What it may say:

| Helper | Effect |
|--------|--------|
| `agent_brief [TEXT...]` | adds to the agent's briefing (system prompt for Claude, first message for Copilot): each `TEXT` a line, or its stdin (`printf … \| agent_brief`, `agent_brief <<EOF`). `agent_briefing_is_open` says whether there is an agent to tell (not in dev-server's demo container) |
| `agent_mcp_server [--timeout SECONDS] NAME COMMAND [ARG...]` | gives the agent the stdio MCP server `COMMAND ARG...` as `NAME` (with `--timeout`, the agent waits that long for one of its tool calls), its tools offered to it as tools (a plugin writes one with `mcp_tools.py` of the agent service: `sys.path` gets `$SANDBOX_LIB`, then `from services.agent.container.mcp_tools import Tool, serve`) |
| `agent_mcp_tool_limit [SECONDS]` | with SECONDS (an agent's own stage), the agent gives an MCP tool call at most that long, whatever a server's `--timeout` says (deepseek: 60 s); without, prints that limit ("" for none), for a plugin whose tool is a long poll to keep within it |
| `agent_launch_wrap COMMAND` | replaces the agent's default binary in its `launch.sh`; word-split, so it may include flags up to the point the agent's own flags begin |
| `agent_identity FIELD` | prints `name`, `gitName`, `gitEmail` or `branchPrefix` of the agent that runs |
| any `export` | inherited by the agent and by its hooks (this is how git-workspace's `pre-push` hook sees `$AGENT_BRANCH`) |

```sh
# shellcheck shell=sh
git clone "$REPO_URL" /workspace
cd /workspace
AGENT_BRANCH="$AGENT_BRANCH_PREFIX/$(date -u +%Y%m%d)-$RUN_ID"
export AGENT_BRANCH
git checkout -b "$AGENT_BRANCH" "origin/${BASE_BRANCH:-main}"

printf 'You are resuming run %s on branch %s. This message is informational context only.\n' \
  "$RUN_ID" "$AGENT_BRANCH" | agent_brief
```

Keep briefings explicitly informational, otherwise the agent treats them as a task and starts
working before the user has asked for anything.

### `settings.json` — managed policy fragment

Merged by `src/services/agent/container/merge-settings.py` into the selected agent's `managedSettings` path at boot
(`/etc/claude-code/managed-settings.json` for `claude`), in priority order, starting from
`settings-base.json` (an empty `{}`). Merge rules:

- objects merge key by key,
- lists **concatenate**, so several plugins can each add an entry to the same `hooks` array,
- on scalar conflicts the later (higher-priority-number) fragment wins.

The result is written by root, outside `/workspace`, mode `0444`, so the agent does not relax
its own policy by accident; a guardrail, like every hook in it. Fragments are written in the schema of one agent, so a plugin contributing one
usually declares a `requiredAgent` too.

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "*",
        "hooks": [{ "type": "command",
                    "command": "/opt/plugins/agent-status/bin/agent-status.py" }] }
    ]
  }
}
```

### `bin/`

| Directory | Mode | Owner-visible to | Use for |
|-----------|------|------------------|---------|
| `bin/` | 555 | everyone, incl. `node` | hook scripts and helpers Claude or the agent stage invokes |

Everything else under the plugin directory is 444 with 555 directories.

## Anatomy of a driver

A driver is a directory under `drivers/<name>/`, its name the directory's (what `--skip` names).
What `install.sh` and `install-host.sh` do for it they take from two files of its own, both
optional: a directory without `driver.json` gets nothing installed.

| Path | Runs as | When |
|------|---------|------|
| `driver.json` | — | read by `install.sh` and `install-host.sh` before either changes anything (where the host has no python3, `install-host.sh` installs its packages first and checks the manifests and `--checkout DIR` right after, before changing anything else) |
| `setup.sh` | you | `install.sh`'s install hook: after the uv environment, before the driver's launchers and units |

### `driver.json` — the manifest

```json
{
  "name": "web",
  "description": "The web UI's server.",
  "skipFlag": "--no-web",
  "flags": [
    {"name": "--bind", "value": "HOST", "help": "the service listens on HOST, without a login, not on loopback; kept by later runs",
     "unitArgs": {"unit": "claude-sandbox-web.service", "args": ["--bind", "{value}", "--insecure-no-login"]}}
  ],
  "launchers": [{"name": "claude-sandbox-web", "command": "serve.sh"}],
  "units": [{"name": "claude-sandbox-web.service", "description": "claude-sandbox web UI",
             "command": "serve.sh", "after": ["network-online.target"]}]
}
```

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `name`, `description` | string | — | Informational; the directory name identifies the driver. |
| `launchers` | object[] | `[]` | Commands linked into `~/.local/bin` (none with `--no-launchers`): `name`, and `command`, a path relative to the driver's directory (the cli driver's `../../run.sh`, the root `run.sh`; a unit's command stays inside it). |
| `units` | object[] | `[]` | systemd units: `name` (`*.service`), `description`, `command` (a path relative to the driver's directory, which the unit's `ExecStart` runs in the checkout), `after` (units it starts after), `system` (bool, default `false`: it may run as a system unit, which `install-host.sh --checkout DIR` registers, and without which `install.sh` stops where systemd runs; the orchestrator's delegation service is one). |
| `flags` | object[] | `[]` | Flags of `install.sh` the driver takes: `name` (`--…`), `value` (its placeholder, none for a switch), `help` (for `--help`). With `unitArgs`, the core appends `args` (`{value}` the flag's) to that unit's command in a drop-in (`<unit>.d/<flag without -->.conf`, the web driver's `bind.conf`), which later runs without the flag keep, and restarts the unit when it changes; as a drop-in sets the unit's whole command, a unit takes one flag's `unitArgs`. Every flag's value goes to `setup.sh`. |
| `skipFlag` | string | — | A flag of `install.sh` that means `--skip <this driver>` (the web driver's `--no-web`, kept from before drivers had manifests). |

The core writes every unit itself, in one place for every driver: the user unit with `install.sh`'s
`PATH`, its `ExecStart` pointed at this checkout when it ran another's (and the unit restarted, but
from inside itself, where its caller restarts it), a user unit beside a system one disabled and
removed; the system unit with `User=NAME` and the user's `~/.local/bin` on its `PATH` when NAME has a
home directory, else the system directories alone, with a warning (INST-86, INST-87). A manifest
names no unit directive beyond the keys above, and none of another driver's. A launcher, unit or flag
two drivers declare, or a flag of the installers' own, refuses the install before anything changes.

### `setup.sh` — install hook (your user)

Executed (not sourced) by `install.sh` as you, from the checkout, with `SANDBOX` (the checkout),
`INSTALL_YES` and `INSTALL_DEV` (`1` or `0`), and each flag of its own driver as
`DRIVER_FLAG_<NAME>` (`--bind` → `DRIVER_FLAG_BIND`; `1` for a switch, unset when not given). It
does what a manifest cannot declare: the web driver's builds the pages (`npm ci && npm run build`
in `web/`), installing Node into `~/.local/node` first where `--yes` allows it. A status other than 0
stops `install.sh`, naming the driver. `install-host.sh` runs no driver's code: as root, it only
registers the units the manifests of its own copy mark `system`, never reading a manifest of
`--checkout DIR`, which NAME may write (see SECURITY.md, INST-81..83).

## The credential proxy


The core's own host-side component ([src/services/credproxy/host/proxy.py](src/services/credproxy/host/proxy.py)): reverse
proxies on the HOST that add a credential to each request, one per route, and refuse what a route
does not allow. Any agent's or plugin's `host.sh` declares routes for it:

```sh
# shellcheck shell=bash
credential_proxy_serve <name> "$ROUTES_JSON"   # src/services/credproxy/host/credential-proxy.sh
```

It starts one proxy for those routes (or shares the one this project's other running sandboxes
started with the same routes; the last run to exit stops it, the next start sweeps one a killed
run left), and hands the container only the unix sockets, read-only at
`/run/credential-proxy/<name>`, each route's `containerEnv`, and its `credentialEnv` set to
`proxied-on-the-host`. In the container the core's forwarder
([src/services/credproxy/container/credential-proxy.sh](src/services/credproxy/container/credential-proxy.sh), before
the agent's and the plugins' agent stages) bridges each socket to its route's loopback port, as
the `routes` file the proxy wrote beside them says, and lists the routes in the briefing (`"brief":
false` leaves one out: an agent's own). `upstream-proxy` serves the project's routes this way, the
claude agent [its own](REQUIREMENTS.md#claude), the copilot agent
[its own](REQUIREMENTS.md#copilot).

A route holds what [upstream-proxy's](REQUIREMENTS.md#upstream-proxy) do, and:

| Key | |
|-----|---|
| `allowMethods`, `allowPaths` | what it relays (unset: everything). A path matches a prefix on whole segments, each decoded on its own; one with a `.` or `..` segment, however encoded, is refused |
| `auth.provider`, `auth.options` | instead of `auth.credential`: a `.py` file under `agents/` or `plugins/` whose `provider(options, core)` returns what has a `headers()`, asked for every request (Claude's login, refreshed on the host). Only a stage names one: upstream-proxy refuses it in a project's route |
| `stream` | the answer relayed as it arrives (chunked), never rewritten: server-sent events, streamed messages, MCP |
| `brief` | `false`: not in the agent's briefing |

Only a plugin's routes reach the run's other containers (`containers`: `siblings`, `both`), through
`sibling_pass`; an agent's must say `"containers": "sandbox"`.

## The polling service

What a project's plugins show beyond its sessions (its pull requests with their CI, its issues,
its branches, a run's demo) is the project's **view**. The [polling service](REQUIREMENTS.md#polling-service)
([src/services/poll](src/services/poll)) keeps it, once for every driver: the web UI draws it, and
the delegation service's `wait_sessions` reads a pull request's CI from it (ORC-97, ORC-110), so a
project's sources run once however many pages, waits and drivers look (#229).

**Where it runs.** One process per user (POLL-01), on `~/.local/state/claude-sandbox/poll/daemon.sock`
in a directory only the user can reach (0700, refused where it is a link, not the user's or open
to others: POLL-23), never mounted into a container (POLL-24). The driver interface's `views`
client starts it where none answers, as `sessions` starts the session daemon, and it exits 60 s
after its last client went (POLL-02). A run never starts it. A client of newer code has an older
service make way, as with the session daemon. It loads the host services' environment file
(INST-90) and runs every call with that environment less every setting (POLL-21); a client whose
`SANDBOX_PROJECTS_DIR` or `SANDBOX_AUTH_FILE` resolves elsewhere is refused, both paths named
(POLL-22), so one view per project is shared only by clients that mean the same project.

**It knows no plugin** (layer 3). Whoever starts it hands it the driver interface's job command
(`python -I src/interfaces/driver/host/views.py job …`, in the uv environment), and it runs, as a
process of its own each in a session of its own (POLL-10), with stdout one JSON line (`{"ok": …}`
or `{"error": why}`). The job reads the configuration and runs the plugin's code under the plugin
interface's supervisor (`in_process`: a subreaper that kills the call and whatever it started, even
what left its session, at the call's timeout: SEC-30); the service kills the job's session a grace
after that timeout itself, and, a subreaper too, whatever a killed job left behind:

| Job | What the driver interface does in it |
|-----|--------------------------------------|
| `paths` | the service's own `SANDBOX_PROJECTS_DIR` and `SANDBOX_AUTH_FILE`, resolved, which every client's must be (POLL-22); run once at its start |
| `catalog P` | resolves project P's configuration without a role (POLL-04), loads its enabled plugins (their `register(api)`; a bash one's `web.sh` is one source, `web.sh`) and prints its agent, its plugins and repo, each source (plugin, name, priority, interval, timeout), the tie and map filters and the declarations (commands, servers, status commands), the actions each registered (a bash one's: any, its `web.sh` says whether it did it), and the files the configuration was read from as they were (the project's, its group's, `settings.json`). An exception in a `register` is a note, the other plugins described (PLG-17) |
| `source P PLUGIN NAME SECONDS` | the same configuration, then that one source (a `plugin.py`'s function, or the bash `web.sh` in a shell of its own), held to SECONDS (its timeout, from the catalog): its result; a failure (a `web.sh`'s `die`) is the job's error, so the last result stands |
| `action P PLUGIN NAME ARG` | that plugin's action with ARG as data (a `plugin.py`'s function; a bash `web.sh` with `WEB_ACTION`, `WEB_ACTION_ARG`): done, or what failed |

A `plugin.py`'s source or action is handed the view's token interface (`view.token`): the token
providers of the project's enabled `plugin.py` ones, in its configuration without a role
(`load_project(env, without_role=True)`, `tokens_of(…, without_role=True)`), so github's sources get token-auth's `pollTokens` token (PLG-34, TOK-54).

It runs a project's catalog when the project is first asked about and again before the next call
once the project's file, its group's settings or `settings.json` changed (POLL-05), and drops a
project whose file is gone (POLL-03).

**Scheduling.** Once asked about (`get`, `subscribe`, `want`), a project's sources run at their
own intervals, page or no page, until its file is gone or the service exits (POLL-03). A `want`
(a project, optionally a plugin and a source, optionally an interval, clamped to 2..3600 s: POLL-08) lasts while
its client's connection is open (POLL-07) and can only make a source run more often: the shortest of
its own interval and the open wants' applies (POLL-06). One call of a project's source runs at a
time (POLL-09); a call past its timeout (the source's, 1..120 s, default 30 s; 30 s for an action)
is killed (POLL-11), and a failed or killed call leaves the source's last result standing, with a
note naming the plugin, the source and why (POLL-12); so does an answer that is not of a part's
shape (`compose.check`: its keys and their types, declarations of its own plugin alone, filters
that are ties and maps), or one past 64 MiB, whose job is killed. A bash `web.sh` runs at the
interval its last answer's `web_poll` named, else every 300 s.

**Cache and composition.** For each project, each source's last result and when, in memory alone
(POLL-20). The view (`compose.py`) is those results laid together in plugin priority order (ties by
name), then each plugin's tie and map filters in priority order, each applied to the items of the
plugins of a lower priority alone (PLG-29..PLG-31), with the catalog's agent, plugins, repo and
declarations and the notes: the shape the page has always drawn (`lists`, `run_items`,
`session_items`, `live`, `branches`, `branches_error`, `notes`, `commands`, `servers`,
`on_status`, `checkout`, `agent`, `plugins`, `repo`). Until a source of the project answers, the
view says it is not described yet (POLL-15): `described` false and a note saying so (a project
whose plugins have no source is described once its catalog is in). The plugins' tie and map filters
are a plugin's code too: each project's view is composed by a thread of that project's own, outside
the service's locks, so no project's filters hold another's view back; each filter's jq is killed
after 5 s (a note naming the plugin), and all of them when the service leaves, however it leaves.
An answer the same as its source's last composes nothing anew while the last build was clean; one
that failed, or failed in part (a filter that timed out, a jq that could not start), is built again
on the next answer and on a refresh. A view that cannot be composed keeps its last, with a note
saying why.

**Its API**: one JSON line a request, as the session daemon's, each answered in order on the
connection, which may carry many: its wants and subscriptions last until it closes. Every
connection says `hello` first. What it sends a client is queued and written by a thread of the
connection's own, so a client that does not read holds nothing of the service's.

| Request | Answer |
|---------|--------|
| `hello {projects_dir, auth_file}` | refused where they differ from the service's (POLL-22) |
| `get {project}` | the view as last composed, without waiting (POLL-14) |
| `subscribe {project}` | the view now, then again on the connection each time it changes (POLL-16) |
| `want {project, plugin?, source?, seconds?}` | nothing; lasts while the connection is open (POLL-06..POLL-08) |
| `refresh {project, plugin?, source?}` | the view, once each source called has answered or been killed (POLL-17) and the view has them; where it is still being composed 15 s later, as it was, with a note saying so |
| `action {project, plugin, name, arg}` | done, or its message; then that plugin's sources are refreshed (POLL-18). An action of a plugin not enabled, or not registered, is refused (POLL-19) |

It takes nothing else from a client: a project of its projects directory, names of what the
catalog lists, an interval and an action's argument, which reaches the action as data (POLL-25).

**Who reaches it**, through the driver interface's `views` alone (drivers use nothing else):

- **The web UI server** wants every project of its projects directory, naming no interval, for as
  long as it runs, and subscribes to each (WEB-232), on one connection the driver interface's
  `views.Watch` holds (a project added is wanted within 2 s; a service lost is reached again and
  every project wanted anew, the views as they last came meanwhile): `state.described` is what the
  pushes said, in the order they came, and a project none came for yet is "not described yet", with
  why where the service cannot be reached. A view that says "not described yet" (a service started
  anew has none: POLL-20) replaces no described one (`views.kept`): its pull requests, servers and
  status commands stand until the sources answer again. A plugin's server that runs is reused
  whatever the view says; one not declared yet (a bash plugin's `web.sh` not in yet) is waited for
  20 s, then answered 503, to try again. Its projects directory is the polling service's: a
  `--projects` that is another one is refused at the start (WEB-04, WEB-235). The page reads a
  project's view every 10 s; the cleanup offers are the refresh's own answer.
  `GET /api/projects/<name>` answers it and runs nothing (WEB-233); the cleanup offers refresh the
  session's project first (WEB-234), and a yes to an `on_delete` is `views.action`. Live items come
  in the view like any; the web UI keeps re-reading a bash plugin's `web_live_items` file until that
  plugin is migrated.
- **The delegation service**, while a `wait_sessions` call is open, wants the projects of the
  sessions it waits on, naming no interval (ORC-111), on a `views.Watch` of the wait's own, which
  starts from the views the earlier waits kept (a "not described yet" replaces none), in a
  thread of its own (a service that cannot be reached holds no wait up: the CI is unknown until it
  answers), greeted with the run's starter's projects directory and authentications file; and reads
  each session's pull request and its CI from their views (ORC-110): it runs no plugin code, so an
  orchestrator's agent can make the host poll neither another project nor more often than the
  plugins declare.

`run.sh --web` and `--web-action`, which ran every `web.sh` of a project at each ask, are gone: the
polling service is the one place a project's sources run.

## The web server

### How the server is built

[drivers/web](drivers/web) is a driver: all it uses of the core is the driver interface
([Architecture](#layers)). Inside, it is three layers of its own, each calling only the one below it:

- **`api/`** (and `front.py`, `proxy.py`): HTTP and nothing else. A route takes its request
  (a shape in `api/models.py`), calls the domain and answers; it decides nothing itself.
  `front.py` comes before the routes: the guard, a plugin's server under `/plugins/<name>/`, a
  run's demo subdomain.
- **`domain/`**: what the server is about, as plain Python that knows nothing of HTTP (no
  FastAPI in it): sessions, projects, plugins, authentications, sign-ins. What does not hold
  is `errors.NotFound` or `errors.Conflict`, which the API answers with 404 and 409. What
  everything shares while the server runs is in `domain/state.py` (its sessions, what
  plugins last said, the lock over them), not scattered over modules.
- **`infra/`**: what touches the machine: paths, a run as a process (the driver interface's),
  unix sockets, files written in one step.

A module names another's by its module (`sessions.start(…)`, `state.sessions`), never by
importing the name alone: where the layers meet stays visible, and a test can replace what a
module uses. The domain is threads and locks; `async` is for the
edge only (a chat's event stream, the proxy). `main.py` starts it all.

### The API

What the pages call, under `/api`, all of it behind the same guard as the pages (our own page
only: the `Host` and `Origin` checks in `guard`). JSON in and out (a body as
`Content-Type: application/json`); an error is `{"error": …}` with its status: 400 a bad request
(a body not of the route's shape too), 404 nothing there, 405 another method (its `Allow` says
which), 409 not now (an ended session, a name taken, no sign-in under way), 500 the server failed.
The server describes it itself: `/api/openapi.json`, and `/api/docs` to try it in the browser.
What each route takes and answers is a shape in [drivers/web/api/models.py](drivers/web/api/models.py); the
page's types are generated from them (`web/src/api/schema.ts`, by `npm run api-types` in `web`),
and the tests fail while it is stale. An item a
plugin lists that is not of the page's shape (no `url`, say) is left out, with a note on the project.

| Method and path | What it does |
|---|---|
| `GET /api/state` | the projects, the roles, and every session: what the dashboard draws, in one call |
| `GET`, `POST /api/projects` | the projects' names; a new one, `{name, group, repo}` (201) |
| `GET`, `DELETE /api/projects/<name>` | its view, as the polling service last composed it (lists, items, its agent; nothing run for it); delete it (409 while it has sessions) |
| `GET`, `PUT /api/projects/<name>/config` | its settings, with what every plugin and agent declares; save them (the body is the file's JSON) |
| `GET`, `POST /api/sessions` | every session; a new one, `{project, kind: run\|resume, run_id?, task?, images?, role?}` (201: a run as `role`, any, the first without) |
| `GET`, `DELETE /api/sessions/<id>` | one session; delete it, stopped first, `{tidy: [url…]}` tidying up those of its items too; deleting an orchestrator's run deletes the sessions it started too (ORC-103) |
| `POST /api/sessions/<id>/stop` | stop it: its container goes, its entry stays, to read and resume |
| `GET /api/sessions/<id>/cleanup-offers` | what to offer to tidy up along with it |
| `GET /api/sessions/<id>/events` | its conversation as server-sent events: a snapshot, then each event |
| `POST /api/sessions/<id>/messages` | a message, `{text, images?, files?, nonce?}` |
| `POST /api/sessions/<id>/interrupt` | stop the agent's turn |
| `PUT /api/sessions/<id>/model`, `…/effort` | `{id}`, `{level}`: what its agent runs on from its next turn, this session's alone and kept for its resumption; 400 for one the agent did not list, 409 on an ended session |
| `POST /api/sessions/<id>/questions/<ask>/answer` | `{answers}`, or `{cancel: true}` |
| `DELETE /api/sessions/<id>/tasks/<task>` | stop a task the agent runs in the background |
| `POST /api/sessions/<id>/calls/<call>/background` | send the task a tool call waits on to the background |
| `POST /api/sessions/<id>/sides` | a side chat, `{text}` its first question (201, `{id}`) |
| `POST /api/sessions/<id>/sides/<side>/messages`, `…/interrupt`; `DELETE …/sides/<side>` | ask in it; stop its turn; close it |
| `GET /api/sessions/<id>/plugins/<plugin>/commands/<name>` | a plugin's `web_command` for the session's run, with the page's optional `arg` |
| `GET /api/roles`; `PUT`, `DELETE /api/roles/<name>` | the roles, `{name: {label, description, briefing, demo, auth}}`, with what is declared; add or replace one; delete one |
| `GET /api/groups/<name>/models` | the models the group's agent's API lists, asked with the group's credential (WEB-188), for the role form's model |
| `GET`, `POST /api/groups`; `DELETE /api/groups/<name>` | the project groups, each `{name, projects}` (`""`: projects in none); add one, `{name}` (201); delete one no project or role is in |
| `GET`, `PUT /api/settings` | this machine's settings (`settings.json`, its `groups` among them) |
| `GET`, `PUT /api/auth` | your authentications, secrets masked; save them |
| `PUT`, `DELETE /api/auth/<name>/files/<field>` | an authentication's file (the body is the file) |
| `GET`, `POST /api/agents/<name>/sign-in` | start the agent's sign-in and go on to its page (a link to follow); hand it the code, `{code}` |
| `GET /api/agents/<name>/sign-in-status` | `{signedIn}` |
| `GET /api/agents/<name>/suggestions` | what the agent's `suggest` prints: `{key: [name, ...] or why there are none}` |
| `POST /api/server/sync` | pull main, run `install.sh` (no root: what the host then lacks, it says, with the `install-host.sh` command); under systemd, restart the drivers' running units, user or system, other than the server's own (a refused or failed restart is reported, naming the unit), then restart the server |

## Migration to Python host sides

The redesign runs in phases; a phase leaves everything working. A plugin's host side is either a
`plugin.py` or the bash `host.sh` and `web.sh`, never both (PLG-15), so each plugin moves in one
step; while any bash plugin is left, the host stage and the polling service run both kinds,
interleaved by priority. The container side stays shell throughout, and the agents keep their
bash `home.sh` and `host.sh` (not part of this redesign).

| Phase | What | Requirements |
|-------|------|--------------|
| 0 | The host services' environment file: written by `install.sh`, loaded by the web UI server, the delegation service and the session daemon | INST-88..INST-95 |
| 1 | The Python plugin interface: `plugin.py`, `register(api)`, the host hooks and every helper, sources, actions, tie and map, declarations; Python and bash host stages interleaved in one host-stage process; bash ties and maps recorded, applied by `compose.py`; `run.sh --web` runs both kinds once each and composes | CFG-14, PLG-14..PLG-32, SEC-28, SEC-29 |
| 2 | The token interface; token-auth to `plugin.py` (provider, `pollTokens`), its GitHub side out; the `github` plugin (`plugin.py`: host hooks, sources, close-pr; container: `gh`, git credentials, briefing) | PLG-33..PLG-36, TOK-21, TOK-33, TOK-50, TOK-54..TOK-60, GH-01..GH-22, CFG-16, SET-15, PLG-05, WEB-176 |
| 3 | The polling service; the web UI and the delegation service read from it; `run.sh --web`/`--web-action` removed; the polling service loads the environment file | POLL-01..POLL-25, WEB-38, WEB-163, WEB-232..WEB-234, ORC-97, ORC-110, ORC-111, SEC-30 |
| 4 | Every other plugin to `plugin.py` (dev-server's and gcp-vm's live items as 2 s sources) | PLG-37, MIR-07 |
| 5 | The bash host side removed: `plugins.sh`'s `web_*` and plugin sourcing, `stage.sh`'s plugin part (the agents' stay) | PLG-38, PLG-39 |

## The Docker broker


Whoever may use the Docker socket is root on the host (`docker run --privileged -v /:/host …`), and
the web UI is reachable over the network and starts containers that agents run code in. So on a
systemd host `install-host.sh --user NAME` sets up a broker ([src/broker/broker.py](src/broker/broker.py)), and NAME needs
no `docker` group: a root service, socket-activated on `/run/claude-sandbox/broker.sock`, which
only NAME may open. It runs from root's copy in `/usr/local/lib/claude-sandbox`, never from the
checkout NAME can write.

claude-sandbox never hands it a `docker` command line. It speaks a small typed API
([src/broker/sandbox_api.py](src/broker/sandbox_api.py)): one JSON request a connection,
`{"v": 1, "op": …, "args": {…}}`, each op's fields checked (an unknown one is refused), and what
Docker gets built from them there, by the broker alone: for `sandbox.create`, a JSON body for
Docker's API (`POST /containers/create` on its socket), for every other op a `docker` argv:

| Op | What it takes |
|----|---------------|
| `sandbox.create` | `name`, `image` (`claude-agent[:…]`, `claude-sandbox-…[:…]`, or the id of one, or of one of your containers' images), `env`, `mounts` (`source`, `target`, `readonly`), `features` (`tun`, `net_admin`, `kvm`, `sysbox`), `ports` (`container`, `host_ip`, `host_port` ≥ 1024), `network` (`bridge`, `none`), `user`, `workdir`, `entrypoint`, `command`, `labels` (`claude-sandbox.*`), `interactive`, `tty`, `remove`, `init`, `host_gateway`, `drop_capabilities` |
| `sandbox.start`, `stop`, `remove`, `exec` (no `env`), `inspect`, `logs`, `list` | your own containers alone (labelled `claude-sandbox.owner=<uid>` as the broker made them): another's is no such container |
| `image.build` | `tag` (`claude-agent[:…]`, `claude-sandbox-…`), `build_args`, `labels`, `target`; the context a tar on the connection, packed by the client as you (following `.dockerignore`): no `--allow`, `--network`, `--secret` or path of yours |
| `image.list`, `image.prune` (dangling ones), `host.info` (runtimes, version) | |

Never `--privileged`, a host namespace or a security option: there is no field for them. What an op
prints and reads (an exec, an attached start, a build's context) goes as frames on the connection,
through a pty of the broker's when a terminal was asked for; the client never hands over its
environment or file descriptors. Bind mounts: an absolute path under NAME's home, `/tmp`, `/var/tmp`
or `/run/user/<uid>`, owned by NAME, with no symlink on the way. The broker opens it component by
component (`O_NOFOLLOW`) and hands Docker a bind mount of that open file in its own root-only
`/run/claude-sandbox-broker`, until the container has started, so nothing NAME renames or swaps in
afterwards changes what is mounted. The host's CA certificates (`/usr/local/share/ca-certificates`)
are mounted read-only.

A container's `env` holds the run's secrets (`NB_SETUP_KEY`,
`upstream-proxy`'s `containerEnv`). A process's command line (`ps`, `/proc/<pid>/cmdline`) is
readable by every user on the host, so `env` is never on one: neither the broker nor your own
`docker` (no broker) runs `docker create --env NAME=VALUE`; the values go in the body of Docker's
API request, on its socket. Without a broker, that is the socket of `DOCKER_HOST` or of the current
docker context, which must be a unix socket (`unix://…`): a `tcp://` or `ssh://` Docker is refused.
Plugins hand `sandbox_docker` requests that carry env values on stdin (`sandbox_docker run -`), not
as an argument. Still visible to those who may read them anyway: `docker inspect` (the `docker`
group, which is root), and `/proc/<pid>/environ` of the container's processes (their uid, and root).

Its one client is layer 2's
[src/orchestration/host/sandbox_docker.py](src/orchestration/host/sandbox_docker.py), which only the services use: the sandbox service
([src/services/sandbox](src/services/sandbox)) calls it for the driver interface's runs and hands it on to the plugins (a plugin's host.sh as
`sandbox_docker OP [JSON]`, its Python as `services.sandbox.host.docker`): `BrokerDocker` where the broker's socket is (or the one
`CLAUDE_SANDBOX_BROKER` names), `LocalDocker` otherwise, which runs the very same argv as you (a
laptop, where you own Docker anyway; `CLAUDE_SANDBOX_BROKER=""` asks for it). The run says which:
`🐳 Docker: …`.

## Repository layout

The core is five layers under `src/` ([Architecture](#layers)); what is written against them
sits beside it, each kind in a directory of its own.

| Path | Purpose |
|------|---------|
| [install-host.sh](install-host.sh) | the host's machine-wide setup, as root: packages, Docker, Sysbox, Docker's build cache, the Docker broker; with `--checkout DIR`, the system units the drivers' manifests mark `system` |
| [install.sh](install.sh) | sets a checkout up, without root: checks the host, the uv environment, the projects of `--project`, and every driver under `drivers/` but those skipped (`--skip`): its install hook, its launchers, its systemd user units, from its `driver.json` |
| [run.sh](run.sh) | the command line: a link to [drivers/cli/run.sh](drivers/cli/run.sh) |
| [pyproject.toml](pyproject.toml), [uv.lock](uv.lock) | the uv project: Python version, and the test tools as its `dev` group |
| [Dockerfile](Dockerfile) | image: base tools, agent install stage, plugin install stage, the core's `container/` sides, permissions |
| [src/broker/](src/broker) | **layer 1, the Docker broker**: `sandbox_api.py` (the typed operations, their checks and the `docker` argv, shared with the client), `broker.py` (the root service that runs them for the sandboxes' user; see [The Docker broker](#the-docker-broker)) |
| [src/orchestration/](src/orchestration) | **layer 2, Docker orchestration**, which only the services use: `host/` (the host's Docker: `sandbox_docker.py`, the broker's client or your own docker; `image.py`), `container/` (**from started container to running agent**: `entrypoint.sh`, `agent-setup.sh`) |
| [src/services/](src/services) | **layer 3, what plugins, agents and the driver interface share**: `sandbox/` (a run's sandbox: its stage helpers, what a host stage is sourced with, `pass_*`, `on_exit`, `sandbox_docker`; `chat-wire.mjs`, the chat events the agents' `chat.mjs` speak and the web UI draws; and, for the driver interface alone, the host stage as a process, the run's image and container, and the session daemon, which holds every run that outlives its starter and keeps its conversation), `agent/` (what plugins say to the agent: briefing, managed policy, launch wrapper, MCP servers; `chat-bridge.mjs`, how a chat bridge finds its agent's SDK and CLI), `credentials/` (short-lived tokens minted on the host, and the token interface between a plugin that mints them and one that needs them), `credproxy/` (the credential proxy), `delegation/` (the contract between an orchestrator's agent and what serves it on the host), `poll/` (the polling service: every project's view, its plugins' sources run once for every driver) |
| [src/interfaces/plugin/](src/interfaces/plugin), [src/interfaces/agent/](src/interfaces/agent) | **layer 4, what a plugin and an agent are written against**: which of them run (`host/plugins.py`, `host/agents.py`), what their `plugin.py` is handed (`host/api.py`) and their `host.sh` / `web.sh` are sourced with until removed (`host/plugins.sh`: `web_*`, `plugin_config`; `host/agents.sh`), what runs their stages in the image (`container/`) |
| [src/common/](src/common) | **beside the layers**: the checkout's path, a refusal (`Die`), a line said (`say`), for layers 3, 4 and 5 |
| [src/interfaces/driver/](src/interfaces/driver) | **layer 5, what a driver is written against, and where a run is put together**: project config and settings (`host/config.py`, `scopes.py`), named authentications (`auth.py`), the sandbox's own settings (`kernel.json`), the run (`runs.py`), the runs held on this machine (`sessions.py`), the projects' views (`views.py`: the polling service's client and its jobs), the host services' environment file (`environment.py`), the delegation contract for the driver that serves it (`delegation.py`), the drivers' manifests as the installers take them and what they install of each (`installer.py`, the standard library alone, run with the system's `python3 -I`), its host stages in order (`stage.sh`), the boot's stages in order (`container/`) |
| [drivers/cli/](drivers/cli) | the command line driver: `driver.json` (the `claude-sandbox` launcher), `run.sh` (the launcher, in the uv environment), `main.py` (a run as a session with this terminal attached; `--list`, `--attach`, `--stop`: the sessions held on this machine) |
| [drivers/orchestrator/](drivers/orchestrator) | the orchestrator driver: `driver.json` (its unit, `claude-sandbox-orchestrator.service`, which may run as a system unit), `main.py`, one long-running service per user, opening each orchestrator run's socket as its host stage asks and serving its agent the delegation contract there, checking every request; `serve.sh` starts it in the uv environment (its systemd unit's command, user or system) |
| [drivers/web/](drivers/web) | **the web UI's server**, a driver: `driver.json` (the `claude-sandbox-web` launcher and unit, `--no-web`, `--bind`), `setup.sh` (builds `web/`), `main.py` (starts it), `api/` (the routes by resource, and their shapes in `api/models.py`), `front.py` and `proxy.py` (the guard, a tunnel to a plugin's server such as `code serve-web`, demo subdomains), `domain/` (sessions, projects, plugins, authentications, sign-ins: what the server is about, HTTP aside), `infra/` (paths, the plugin servers' sockets, files written in one step), `serve.sh` (starts it in the uv environment), `serve-oauth.sh` (the same behind Google sign-in) |
| [web/](web) | the web UI's pages — a React app (Vite, TypeScript): the dashboard and a session's chat (`src/pages`), their components by feature (`src/components`), `src/hooks`, `src/api`, `src/lib`, `src/styles` |
| [agents/](agents) | the agents themselves |
| [plugins/](plugins) | the plugins themselves |
| [tests/](tests) | what the tests share and what spans components: `support/` (the harness and the fixtures, registered by the root [conftest.py](conftest.py)), `stubs/`, the architecture's rules (`test_architecture.py`), `run.sh` end to end, the manifests, every agent's launch and chat bridge, and `e2e/` (boots the built image). Each component keeps its own tests beside it: `src/<part>/tests`, `plugins/<name>/tests`, `agents/<name>/tests`, `drivers/web/tests`, `drivers/orchestrator/tests`, `web/tests` (the page's under vitest, `npm test` in web, and the pages in a browser, `web/tests/e2e`), each with `unit/` (one part, what it talks to stood in for) and `integration/` (parts run together). `uv run pytest` runs every Python one; CI runs a component's only when something it depends on changed |

## Dependencies

The project is a [uv](https://docs.astral.sh/uv/) project: `uv sync` creates `.venv` from
`uv.lock`, and `run.sh`, `drivers/web/serve.sh` and the plugins' host scripts (their `python3`) run in
it. Add a library with `uv add <package>` where it saves code that would otherwise be maintained
here — `requests` for the GitHub API (`plugins/github/github.py`), say. Scripts that run
inside the container use the image's system Python, so they stay standard library.

## Feature mechanics

How individual features are implemented, beside the requirements they serve.

### Image build cache check

When nothing a build reads has changed since the image was built (the
Dockerfile, the files it copies, the build args: a label on the image holds their digest), there
is no `docker build` at all

### Docker's build cache

The image is about 3.5 GB, most of it in one layer (the plugins' tools, such as Chromium and
Playwright), and every project's plugin mix and tools make a variant of it. BuildKit's garbage
collector keeps only a few GB of build cache by default, so each build evicts the last one's layers
and nearly every session start rebuilds the image from scratch, which saturates a small host's
disk and CPUs for minutes.

It happens once; later
runs find it set (`src/orchestration/host/configure-build-cache.sh`).

On a Raspberry Pi, keep `/var/lib/docker` on a USB
SSD rather than the SD card: a build on an SD card stalls every running sandbox and the web UI
behind it.

### Authentications

The core (`src/interfaces/driver/host/auth.py`) knows no type and no provider.

### Agent user uid

The agent's
user, `node`, takes the uid of whoever runs `run.sh` (`HOST_UID`, set by the boot in
`src/orchestration/container/entrypoint.sh`)

### Web server entry point

`claude-sandbox-web` is
`drivers/web/serve.sh`, the server (`drivers/web/main.py`) in the uv environment.

### Chat bridge

The agent runs behind a **chat bridge** instead of its TUI: `agents/<name>/chat.mjs`, started by
the agent's `launch.sh` when `run.sh` is given `--chat`. The bridge drives the same CLI the
terminal would, through the vendor's own SDK — the
[Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-typescript) for `claude`, the
[GitHub Copilot SDK](https://www.npmjs.com/package/@github/copilot-sdk) for `copilot` — so settings, hooks,
MCP servers, skills, slash commands and the run's conversation are the ones the terminal has, and
a run started in one can be resumed in the other. DeepSeek Harness (`deepseek`) has no terminal
interface, so its bridge is its only one: it starts `dsh --profile acp` and drives it with the
[Agent Client Protocol SDK](https://www.npmjs.com/package/@agentclientprotocol/sdk), and its
`launch.sh` refuses a terminal. What differs per agent ends at the bridge: each
translates its SDK's messages into one set of chat events ([src/services/sandbox/container/chat-wire.mjs](src/services/sandbox/container/chat-wire.mjs)
lists them) on the container's stdout, and takes prompts, answers, interrupts and the model and
reasoning effort to run on (a pick in the composer, `start_session`'s effort, what a resumed run last
ran with) on its stdin, so the page knows no agent. Its `ready` lists the models and efforts it
offers; a model or effort it does not offer is a warning, never an error, and it stays on its own.

**Claude's retry of a failed turn** (AGT-67 to AGT-73). A main-thread assistant message whose `error` is
`server_error`, `rate_limit` or `unknown` marks the turn as failed. When the turn's `result`
arrives, the bridge sets a timer, posts a `notice` (level `warning`) that says when the timer fires,
and on firing pushes an `<api-retry>…</api-retry>` prompt. The tag keeps a resumed run's replay from
showing that prompt as the user's. A `prompt` or an `interrupt` on stdin clears the timer, as does
the end of the bridge. While the timer runs, the bridge reports the status `working`, not the
`idle` Claude Code reports at the turn's end; an `interrupt` that clears it reports `idle`. The bridge tells a usage limit from other failures by Claude Code's
`rate_limit_event` (`SDKRateLimitInfo`). It keeps the latest event of the turn. A failure with
`error: 'rate_limit'` is a usage limit when that event has `status: 'rejected'`, or when the
message's text starts with one of the SDK's `USAGE_LIMIT_ERROR_PREFIXES`. The reset time is that
event's `resetsAt`, in seconds since the epoch. Where `overageStatus` is `rejected` too and
`overageResetsAt` is earlier, the reset time is `overageResetsAt`: the earlier of the two is when a
request can go through again. Its `rateLimitType` (`five_hour`, `seven_day`, …) names the limit in
the notice. The timer waits 2 minutes (`API_RETRY_SECONDS`) for any other failure. For a usage
limit, it waits until one minute after the reset time, or 30 minutes where there is no reset time
in the future. Tests set these waits from the environment, as they do `API_RETRY_SECONDS`.

### Web app structure

The server needs only `python3` and [uv](https://docs.astral.sh/uv/) on the host (`serve.sh` keeps its environment in sync, [FastAPI](https://fastapi.tiangolo.com) on [uvicorn](https://www.uvicorn.org) among it); `gh` is not needed. The pages are one
[React](https://react.dev) app in TypeScript, [web](web), built with [Vite](https://vite.dev)
(Node 20 or later, with npm) into `web/dist`, which the server hands out: `./install.sh` builds
it (the web driver's `setup.sh`), as does `npm ci && npm run build` in `web`; until it is built the pages answer 503 and say
so. The app picks its page by the address — `/` the dashboard, `/chat#<id>` a session's
conversation — and is grouped into `src/pages` (the two), `src/components`
(by feature: `dashboard`, `chat`, `settings`, and `common` for what they share),
`src/hooks` (the event stream, polling, the theme, …), `src/api` (typed calls to `/api/*`, and the
shapes of what goes and comes back, generated from the server's: see The API below), `src/lib` (what is not React: a conversation built from its events,
tabs, diffs) and `src/styles`. A session's page loads its own part only where there is one: the
chat its markdown ([react-markdown](https://github.com/remarkjs/react-markdown), never as HTML) and
diffs ([jsdiff](https://github.com/kpdecker/jsdiff)), all bundled; only the fonts come from a CDN.

### Claude's credential-proxy routes

Claude's `host.sh` declares routes for the [credential proxy](#the-credential-proxy)
(`host/routes.py` works them out, `host/credentials.py` is the provider the proxy loads):

`connectors`: claude.ai connectors by name or id. `host/routes.py` lists yours with your login
(a `claude-token` cannot) at each start;

The run's `~/.claude.json` gets these and Playwright's, no others (`agent-init.sh`).

### Copilot's home copy

Copilot's `home.sh` does the same with `~/.copilot` (or `$COPILOT_HOME_DIR`) at `/home/node/.copilot`
while `COPILOT_HOME_MOUNT` is on (`0`: `COPILOT_AUTH` is needed), at
`~/.local/state/claude-sandbox/copilot-home/<RUN_ID>`, keeping the run's sessions (`session-state/`)
across starts until the run's session is deleted in the web UI; nothing of it goes back to yours. Its `config.json` comes **without the tokens** a
plain-text login keeps there (`copilotTokens`, `copilot_tokens`, and MCP servers' `authTokens`;
`host/strip-config.py`), or not at all where it is not JSON.

### Copilot's credential-proxy routes

Copilot's `host.sh` declares two routes for the [credential proxy](#the-credential-proxy)
(`host/routes.py`; `host/credentials.py` is the provider): `github`, GitHub's API with only its
`/copilot_internal/` paths (`GET`, `POST`), and `copilot-api`, the Copilot API GitHub names for the
account (`/copilot_internal/user`'s `endpoints.api`, asked on the host at each start;
`https://api.githubcopilot.com` when it cannot be).

### Skipping the token check when a plugin supplies credentials

Because `host.sh` runs after the plugin host stage, it can ask the agent service whether a plugin
supplies credentials itself (`agent_auth_provide` in that plugin's `host.sh`) and skip its own
token check:

```sh
# shellcheck shell=bash
agent_auth_provided || : "${COPILOT_TOKEN:?must be set}"
pass_env COPILOT_TOKEN
```

### Plugin build selection

`run.sh` passes the resolved set to `docker build` as the `ENABLED_PLUGINS` build arg, so only
enabled plugins' `install.sh` execute and a disabled plugin's dependencies stay out of the image
— changing the mix means the next `./run.sh` rebuilds those layers.

### Plugin priorities and flags

From `plugins/*/plugin.json` (priority orders the plugins; github's 12 puts its pull requests before git-workspace's tie (20) and its git credentials before git-workspace's clone; sibling: also handed to dev-server's sibling container; enabledBy: `settings` = no switch, runs once a setting is given).

| Plugin | Priority | Sibling | enabledBy |
|--------|---------:|---------|-----------|
| ca-certs | 1 | true | switch |
| netbird | 5 | — | switch |
| token-auth | 10 | — | settings |
| github | 12 | — | switch (group) |
| upstream-proxy | 15 | true | settings |
| vs-code | 15 | — | switch |
| data-mounts | 15 | — | switch |
| git-workspace | 20 | — | settings |
| permissions | 25 | true | settings |
| project-setup | 25 | — | settings |
| virtualization | 25 | true | settings |
| gcp-vm | 26 | — | switch |
| dev-server | 28 | — | switch |
| agent-status | 30 | — | switch |
| orchestrator | 60 | — | switch |

### Plugin implementation files

- token-auth: `plugin.py` (its host hooks: the kinds' checks, `PUSH_PATHS`, the gcp-service-account credentials; its token providers for `github-app` and `gcp-service-account`), each kind's minter; tokens registered with the credentials service are minted and refreshed by it.
- github: `plugin.py` (registers the run's `github-token`, `github-token-all` and `github-permissions`, asked of the token interface; its sources `pulls`, `issues`, `branches` every 60 s; its action `close-pr`), `github.py` (GitHub's API through `requests`, with the token the view was given), `install.sh` (`gh`), `agent-init.sh` (`gh` logged in, git's credentials through `gh`, the briefing), the `gh` wrapper `bin/gh` (`--base`, the token by repo).
- dev-server: `plugin.py` (`DEV_SERVER_COMMAND`; the demo container, started from its host stage in the background once the run's container runs, removed by its exit hook; its source `demos` every 2 s, the runs' demos as `live` items), its MCP tools, `bin/mcp-server`, over `bin/sandbox-server`.
- vs-code: `plugin.py` (the run's mirror, `workspace_mirror`; its server `host/vscode.py`, VS Code in the browser).
- git-workspace: `plugin.py` (the repo coordinates for `agent-init.sh`; its tie of a run's branch to its run; its commands `changes` and `diff`, `host/changes.py`).
- agent-status: `plugin.py` (its source `webhook`, which declares `host/notify.py` its status command where the project names a webhook).
- netbird: `plugin.py` (the `tun` feature; the `NB_AUTH` entry, read from the authentication file; with a netbird-pat, the run's setup key minted through the NetBird API in the run's process, so the PAT never reaches the stage's bash or a command line, and an `on_exit` teardown that deletes the key and the run's peer). The teardown runs when the run ends, fails or is interrupted (SIGINT, SIGTERM, SIGHUP), but not where the run's own process is killed with SIGKILL (NB-05): what is left then is bounded, a single-use key that expires after `keyExpiry` and an ephemeral peer, which NetBird removes once it is offline.
- orchestrator: its MCP server `bin/orchestrator-mcp`; the user's orchestrator service on the HOST (`drivers/orchestrator`) opens the run's socket for it (`delegation_serve`).
- gcp-vm: `plugin.py` (starts the broker; its source `vms` every 2 s, the runs' VMs as `live` items), a broker on the HOST (`host/broker.py`, one per run); its `start` tool is `bin/mcp-server`, over `vm up`.
- project-setup: the sandbox's own Node.js is copied from the official `node` image into `/opt/sandbox-node`.

### token-auth kinds layout

Each kind keeps what it needs in a folder of its own under `plugins/token-auth/`: its minter
(`mint.py`), run on the host, and what the container needs of it (gcp-service-account's
`install.sh`, `agent-init.sh`, `bin/`: the Google identity). The github-app kind has no container
side: what the container does with GitHub tokens (`gh`, git, the briefing) is the github plugin's.
Only the configured kinds' tools are built into the image (`TOKEN_AUTH_KINDS`); with no tokens the
plugin builds in and mints nothing.

### github: the token-auth split

token-auth keeps the credentials: minting, caching, permissions (a role's `tokens`, a group's
`pollTokens`, the permissions form). The github plugin, a group-scope switch (GH-01), keeps what is
GitHub's: the run's `gh` and git, logged in with the tokens it asks the token interface for, the
briefing, and the project's pull requests (with their CI rollup, GH-14), issues (with Resolve, as
its system-scope `resolveRole`, GH-19), branches and close-pr. A `.plugins["token-auth"].resolveRole`
left in `settings.json` is ignored (GH-20): no migration.

### token-auth resolution and first mint

- **Resolved** by `run.sh`: each entry's authentication into its kind's variable (`GH_AUTH`,
  `GCP_AUTH`), whose fields fill the kind's own (`GH_APP_ID`, `GCP_SERVICE_ACCOUNT`, …).
- **First mint** once every host stage is done (the credentials service's `register_credential`,
  [src/services/credentials](src/services/credentials)). The github-app minter picks the
  installation that owns the run's `REPO_URL` (the core's: no other plugin need have run).

### GCP access through upstream-proxy

The host proxy mints the token itself, impersonating
`<serviceAccount>` with your application default credentials (google-auth), caches it, and re-mints it before it expires, so long runs keep working.
See the `gcs` route in [.claude-sandbox.example.json](.claude-sandbox.example.json).

### Dev server: implementation

The agent controls it with its `dev-server` MCP tools (`status`, `start`, `stop`, `restart`, `log`: `bin/mcp-server`), which run `/opt/plugins/dev-server/bin/sandbox-server start|stop|restart|status|log`, as you can in its shell. With the project's `run` false (DEV-93), its host stage starts neither that server nor the demo. And, with a `port` and `run` not false, for you: once the run's container is up, its host stage (a thread of the run's process, `plugin.py`) starts a sibling container, `sandbox-demo-<RUN_ID>`, from the same image, with the run's checkout (`vs-code`'s mirror) at `/workspace`. There `plugins/dev-server/bin/demo-server` runs the `demoSetup` commands once (what the demo needs and the sandbox must not have: credentials of its own, seed data), then the same command, restarted whenever a file the agent edits changes.

Only a run whose role has `demo` on gets the demo (DEV-74), and only one running session per branch of a project (DEV-80..DEV-92). The lock is checked where every start passes, the session daemon (the web UI, run.sh and the delegation service alike), before any container of the run starts, so that a refused start leaves nothing behind and two starts at once cannot both win. It is not kept apart from the sessions: who holds a branch's lock is read from the running sessions the daemon lists (their project, branch, role and whether they have a demo), so a session that died, or whose container is gone, holds nothing, and there is no lock file to clean up. The driver interface works out whether a run has a demo before it asks the daemon to start it (`runs.demo`: the run's configuration, as the run itself reads it, and the plugins' manifest `demo`), and with it the locks its session holds (`sessions.demo_locks`): its project's branch, and for a per-run branch the run whose id it carries; a session on a branch of its own, not known yet, holds its run's. The daemon keeps a session's locks with it (`meta.json`) and refuses a start that would take one a running session holds (Conflict), under its one lock, before the session is made. A per-run branch (GW-04) carries the RUN_ID, so no other session can contend for it before its session is listed with it. On the dashboard the demo is a tag on the branch's heading in running now (WEB-229), never an item in the session's window: while the session's branch is not known, the dashboard shows no demo tag at all, and the chat's demo button reaches it (WEB-231).

### Orchestrator: tools and delegation contract

- **Its tools** are the MCP server `orchestrator` (`plugins/orchestrator/bin/orchestrator-mcp`): `group`, `start_session` {project, role, task, branch?, effort?}, `list_sessions`, `read_session` {id, after}, `send_message`, `answer_question`, `interrupt_session`, `stop_session`, `resume_session`, `delete_session` {id}, `wait_sessions` {ids?, timeout?} (a long poll the service holds until one of its sessions changes or the timeout, at most 600 s, runs out: ORC-96..ORC-102; one whose asker hung up, which the service sees on its socket, ends unanswered and leaves what changed for the next: ORC-108; one asked within 2 s of the previous answer with nothing else asked in between, as the second of several waits in one message is (the agent runs one server's calls one after another), answers at once with that answer's entries for its sessions unless one of them changed since, the 2 s counted from the last answer that did not come about this way: ORC-112, ORC-113; the agent waits 900 s for it, and an agent that cannot be told to wait that long (`agent_mcp_tool_limit`) is asked waits short enough for it). Each is a request of the delegation contract (`src/services/delegation`), asked over the socket its host stage mounted read-only at `/run/delegation`: the run's capability, which nothing else has.

### Orchestrator: delegation service

- **What serves it** is [drivers/orchestrator](drivers/orchestrator): one long-running service per user, `claude-sandbox-orchestrator.service`, a unit its `driver.json` declares and marks `system` (`install.sh` registers the systemd user unit; without a systemd user session, as when the web UI is a system service, `sudo ./install-host.sh --user NAME --checkout DIR` registers a system unit run as NAME, which `install.sh` then leaves be; or `drivers/orchestrator/serve.sh` by hand). It listens in `/tmp/claude-sandbox-delegation-<uid>` whatever started it, so a systemd service and a login shell find the same one (`$SANDBOX_DELEGATION_DIR` says elsewhere); as anyone may make that directory first, a client asks nothing there unless it is the user's alone (0700, not a link), and the service refuses to start in it otherwise. A run never starts it: the plugin's host stage (`delegation_serve`, the delegation service's) asks it to `open` a socket of the run's own, mounts the directory it answers with, and asks it to `close` it once the run is over (it also closes it by itself once the run's host stage is gone). [...] What it opened it keeps in `state/`, so a restart of the service opens the sockets again where the containers have them. It reaches the sessions through the driver interface's `sessions` (the session daemon), and checks every request on the host. Two ops reach further on the host, both through the driver interface: `delete`, with the run's starter's environment as the web UI does the same, runs `agents.forget_run` for a run whose last session it removed (each agent's `forget-run.sh`, which deletes what it kept of the run on this machine, as the dashboard's Delete does; the web server, which sees the run's last session go, ends the run's plugin servers itself: `follow()` in `drivers/web/domain/sessions.py`), and `wait` wants its sessions' projects from the [polling service](#the-polling-service), naming no interval, while it is open (ORC-111), and reads the CI of the pull requests on its sessions' branches from their views (ORC-110): the views the dashboard draws, polled once for both. **What that means for security:** neither runs anything the container wrote or names but a project and a session (SEC-08, SEC-11): the project is one of the group's and of a session the orchestrator started (ORC-65), the run id that session's, and what runs is the user's installed plugin and agent code, never a path or an argument of the container's; what the container controls is only which of its own sessions, and when. It cannot make the host work harder than that: a run has one `wait` open at a time (a new one ends the open one, which answers `[]`), which holds one thread of the service and looks at the session daemon once a second, and its want can make no source run more often than its plugin declared, however many waits there are.

### Orchestrator: starter environment

- **The sessions it starts run with the orchestrator run's starter's environment**: the one the driver interface had before it added anything of the run (your environment less every setting), which `runs.py` keeps in a file of its own for the run's time (`$SANDBOX_STARTER_ENV`) and `delegation_serve` hands the service with the open.

### gcp-vm: broker and MCP server

The agent starts it with its `gcp-vm` MCP tools (`bin/mcp-server`). **The broker.** Its host stage (`plugin.py`) starts `host/broker.py` on this machine, one per run, and hands the container nothing but its socket (`/run/gcp-vm/vm.sock`).

### gcp-vm: web UI chip

The broker writes it to `~/.local/state/claude-sandbox/gcp-vm/items.json` (every run's, under a lock), which its source `vms` reads every 2 s and hands the view as `live` items; it goes when the VM does.

### gcp-vm: SSH key fetch

The broker makes two keys per run: its own, which never leaves this machine, and the agent's, which `agent-init.sh` fetches into `~/.ssh/gcp-vm`.
