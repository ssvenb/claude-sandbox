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

7. **A layer uses only the one below it.** The one exception: layer 5 may use layer 3.
8. **Components of one layer do not use each other.** The only exception: every component may use the sandbox service's stage helpers.
9. **The sandbox service is two things, told apart by the file.** Its stage helpers are for everyone; the sandbox itself (`stage.py`, `sandbox.py`, the session daemon) is the driver interface's alone.
10. **An implementation uses its interface and what that may use.**
11. **`src/common` is beside the layers.** Layers 3–5 may use it; it uses nothing.
12. **Host and container sides are apart** (`host/`, `container/`). The image copies only `container/`.
13. **A driver reads no manifest and runs no hook itself.** It asks the driver interface (`catalog.py`, `agents.py`).
14. **New code goes where its kind lives** ([table](#where-new-code-goes)).

"Uses" means an import, a path into another component, a call of its shell function, or a read of its variable. A comment may name anything.

**Host processes and sessions**

15. **All host services take their environment from one file** (`~/.config/claude-sandbox/environment`). A missing, linked or foreign-owned file stops the service; systemd never reads it.
16. **A session's conversation lives in the daemon**; drivers keep none of it.
17. **A session's process belongs to its holder**, so a daemon restart or crash ends no session.
18. **One run, one session.**
19. **Stopping belongs to the daemon**, through `sandbox.py`.
20. **The session daemon is agent-agnostic.** It knows only the events in `chat-wire.mjs`.

**Plugins and agents**

21. **A plugin's host side is `plugin.py` alone, an agent's `agent.py` alone.** A plugin with `host.sh` or `web.sh`, or an agent with `home.sh`, `host.sh`, `after-sign-in.sh` or `forget-run.sh`, is refused.
22. **What a plugin has for the agent goes through the agent service** (`src/services/agent`).
23. **Long-lived credentials never enter the container.** Short-lived tokens are minted on the host and mounted read-only (`/run/credentials`). The one deliberate exception is the vpn plugin's AnyConnect session cookie, which the server may keep valid beyond 24 hours (SEC-79); the login it comes from stays on the host.
24. **A plugin gets another's tokens only through the token interface**, which names neither plugin; with no provider it goes on without.
25. **Plugin files are root-owned and read-only in the image** (`/opt/plugins`; `bin/` 555, the rest 444). They are guardrails, not a boundary.
26. **Never set an agent's `userEmail` to an address you don't control.**

**Services**

27. **The polling service is the one place a project's sources run** (`src/services/poll`). It knows no plugin.
28. **The broker takes typed operations, never a `docker` command line** (`src/broker`). Its one client is layer 2.
29. **Secrets never appear on a command line.** Container env goes in the API body or on stdin.
30. **The web server has its own three layers** (`drivers/web`: `api/` → `domain/` → `infra/`). Modules are referenced by module name, and `async` stays at the edge.
31. **Container scripts use the standard library only.** Host code runs in the uv environment (`pyproject.toml`, `uv.lock`).
32. **The host is Python; only the installation is bash.** `install.sh`, `install-host.sh` and what they run (a driver's `setup.sh`, `configure-build-cache.sh`) are bash; the launchers `run.sh`, `drivers/web/serve.sh` and `drivers/orchestrator/serve.sh` are POSIX `sh` that start Python; nothing else on the host is a shell script. The container side may be either.

## Layers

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
 ║     (auth.json in the same settings directory: its secrets read by the token providers and the proxy)   ║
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
 ║   · declarations) · container/: shell     ║  ║  ┌─────────────────────────────┐  ║     │
 ║                                           ║  ║  │ agents/claude agents/copilot│  ║     │
 ║  ┌─────────────────────────────────────┐  ║  ║  │  agents/deepseek            │  ║     │
 ║  │ plugins/*                           │  ║  ║  │  agent.py: register(api)    │  ║     │
 ║  │  token-auth → provides tokens       │  ║  ║  │  host/routes.py, credentials│  ║     │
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
 ║ │    spec.py: pass_* · sibling_pass · on_exit · after_host_stages · die                               │ ║
 ║ │    sandbox_docker, docker.py: the host's Docker for a plugin's own script                           │ ║
 ║ │    container/chat-wire.mjs: the chat events every agent's bridge speaks                             │ ║
 ║ │  the sandbox itself (for layer 5 alone)                                                             │ ║
 ║ │    stage.py: a run's host stage as one Python process, alive while the run is (the agent.py and     │ ║
 ║ │      plugin.py hooks in it; no shell)                                                               │ ║
 ║ │    sandbox.py: the run's image and container, built · started · removed                             │ ║
 ║ │    the session daemon (daemon.py · sessions.py · client.py · holder.py): one process per            │ ║
 ║ │      user and HOME, every held run and its conversation, for whichever driver asks                  │ ║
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

### Where new code goes

| New code | Goes in |
|----------|---------|
| something every driver needs from a held run | session daemon + the driver interface's `sessions` |
| a new Docker operation or container field | layer 2 |
| something a plugin needs from Docker (a new `pass_*`) | the sandbox service's stage helpers |
| building, starting or ending a sandbox | the sandbox service itself |
| something several plugins or agents need (credential, proxy, agent word) | a new service under `src/services/<name>/{host,container}` |
| a new stage or manifest key | the plugin or agent interface |
| what a run is, or its configuration | the driver interface |
| a new way to start runs | `drivers/<name>/` |

### Host processes

```
 web UI server (drivers/web)     delegation service (drivers/orchestrator)    run.sh (drivers/cli)
   │ sessions · views              │ sessions · views (wait_sessions)            │ sessions
   │                               │      ▲ /run/delegation/<run>: a run's own   │ (in a terminal:
   │                               │      │ socket, mounted into its container   │  its shell's env)
   ▼                               ▼      │                                      ▼
 session daemon   $HOME/.local/state/claude-sandbox/sessions/daemon.sock (fixed, not XDG_STATE_HOME) ─── holder.py, one per session
   └─ a run as a process of its own: its host stage (stage.py), its image, its container
 polling service  ~/.local/state/claude-sandbox/poll/daemon.sock (still follows XDG_STATE_HOME)
   └─ one process per call: the driver interface's job (a project's catalog; one source; one action)
      on the project's configuration without a role, under its plugin's timeout
```

The session daemon and the polling service are started on demand and exit a minute after their last client.

### The session daemon

```
 driver (the web UI's server, run.sh)                the driver interface's sessions.py, terminal.py
      │  start · list · attach · prompt · tell · stop · remove · watch
      ▼                                             one JSON line a request, on
 session daemon   daemon.py, sessions.py           $HOME/.local/state/claude-sandbox/sessions/daemon.sock (fixed, not XDG_STATE_HOME)
      │  every session: who it is (its run, its starter's project, role and branch),
      │  and a chat's conversation: its events folded, the prompts typed before its agent
      │  was ready, the question that is open, its side chats
      ▼
 holder.py, one per session    keeps what the process prints, takes what it is sent; on pipes (a
      │                        chat) or on a terminal of its own (a run started in a terminal)
      ▼
 the run, as a process of its own (runs.command()): the host stage, the image, the container
```

There are two kinds of session: a *chat* (on pipes, conversation understood) and a *terminal* (raw bytes, kept by the holder).

## How a run boots

```
run.sh (host: drivers/cli → the driver interface, src/interfaces/driver/host/runs.py, Python)
  ├─ loads the project's file, resolves the agent and the enabled plugins, validates config + capabilities
  ├─ the host stage (the sandbox service's stage.py: one Python process, no shell, alive until the container is
  │  gone; the on_exit hooks run then, or within 5 s of a HUP/INT/TERM, PLG-41)
  │    ├─ the agent's agent.py on_home hooks, each enabled plugin's host stage in priority order (its plugin.py's
  │    │  on_start hooks), then the agent's agent.py on_start hooks, all in this process, add to the sandbox's spec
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
| `bin/`, `web/index.tsx`, `tests/` | — | helpers, UI part, tests (left out of the image) |

**Manifest keys:** `name`, `description`, `title`, `priority` (default 50), `enabledBy` (`switch`\|`settings`), `requiredAgent`, `requiredEnv`, `sibling`, `scope`, `section`, `settings` (a setting, or a list's `items` or an object's `fields`, may give `keysFrom`, which the catalog resolves into `keys`: see [Settings](#declaring-settings)), `demo`, `authTypes`, `suggest`.

### `plugin.py` — `register(api)`

| Registration | Runs |
|---|---|
| `on_start`, `after_host_stages`, `on_exit` | in the run's host stage; handed `run` |
| `source(name, interval, fn, timeout)`, `action(name, fn)` | in the polling service; handed `view` |
| `tie(jq)`, `map(jq)` | by the view's composer, over lower-priority plugins' items |
| `command`, `server`, `on_status` | by the web server |
| `provide_token(type, mint, gives?, answers=…)` | through the token interface |

`run` offers `pass_env`, `pass_value`, `pass_mount`, `pass_feature`, `pass_port`, `pass_build_arg`, `sibling_pass`, `plugin_siblings`, `plugin_spec`, `agent_home_spec`, `workspace_mirror`, `sandbox_docker`, `register_credential`, `credentials_dir`, `credential_proxy_serve`, `delegation_serve`, `agent_auth_provide`, `config`, `token`, `has_token`, `die` and `env`.
`view` offers `config`, `env`, `repo`, `token` and `note`.

The agent stage adds the agent-service helpers `agent_brief`, `agent_mcp_server`, `agent_mcp_tool_limit`, `agent_launch_wrap` and `agent_identity`.

### `agent.py` — `register(api)`

| Registration | Runs |
|---|---|
| `on_home` | in the run's host stage, before every plugin's host stage; handed `run` |
| `on_start` | in the run's host stage, after every plugin's host stage; handed `run` |
| `after_host_stages`, `on_exit` | as a `plugin.py`'s |
| `after_sign_in` | by the driver interface (`agents.py`), after a sign-in on the dashboard |
| `forget_run` | by the driver interface, once a run is deleted; handed its RUN_ID |

`run` is a `plugin.py`'s, plus `agent_auth_provided`. `home.sh`, `host.sh`, `after-sign-in.sh` and `forget-run.sh` are refused.

### The token interface

```
 consumer plugin (github)                          provider plugin (token-auth)
   run.token(type, which) · run.has_token(type)      api.provide_token(type, mint, gives?, answers=…)
   view.token(type)                                     │
          │                                             │
          ▼                                             ▼
   credentials service: tokens.py (L3)  ── only providers enabled in the request's configuration answer
          │                                 (a run's: its role · a view's: without role, hostTokens)
          ▼
   a token, or None + why  →  register_credential → /run/credentials/<name> (ro)
```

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

<a id="declaring-settings"></a>
Every setting is declared by its owner (`plugin.json`, `agent.json`, `kernel.json`) with a `scope` and a `section`, and no two owners read the same variable.

A plugin's setting may take the keys it allows from a file of the plugin's: `keysFrom: [file, key]` names a JSON file in the plugin's folder and an object in it (token-auth's `github-app/permissions.json`, TOK-65), and may sit on a setting, on a list's `items` or on an object's `fields`. The driver interface's catalog (`src/interfaces/driver/host/catalog.py`) resolves it into `keys`, that object's keys, so that drivers still read no manifest and see only `keys`. It resolves `file` inside the plugin's folder: a path that leaves the folder counts as unreadable. A plugin whose `keysFrom` file or key cannot be read is left out of the catalog, with a logged error naming the plugin and the file, as a plugin with any other broken manifest is.

### The project's view

| A source returns | Shown as |
|---|---|
| `lists` | sections of items on the project's panel |
| `run_items`, `session_items`, `live` | items on a run's session row |
| `branches`, `branches_error` | the start box's branches |
| `notes` | why there is nothing to list |
| `on_status` | a status command |

An item is `{title, url, ref?, note?, status?, status_text?, icon?, start?, on_delete?, branch?}`.

## The driver interface

| Path in `drivers/<name>/` | Runs as | When |
|---|---|---|
| `driver.json` | — | read by the installers: `launchers`, `units`, `flags` (`unitArgs`) |
| `setup.sh` | you | `install.sh`'s install hook, for what a manifest cannot declare |

## The credential proxy

```
 HOST                                                       CONTAINER
 credential_proxy_serve NAME ROUTES                         credential_proxy_forward (before agent stages)
   proxy.py: one proxy per route set,      unix sockets       forward.py: each socket → its loopback port
   adds the credential, enforces       ─── /run/credential-proxy/NAME (ro) ───►  agent sees containerEnv,
   allowMethods / allowPaths                                   credentialEnv = "proxied-on-the-host"
```

Route keys: `allowMethods`, `allowPaths`, `auth.credential` \| `auth.provider` + `auth.options`, `stream`, `brief` and `containers`.

## The polling service

```
 web UI server ──────┐   driver interface `views`:
 delegation service ─┘   hello · get · subscribe · want · refresh · action   (one JSON line a request)
          ▼
 polling service (L3)   ~/.local/state/claude-sandbox/poll/daemon.sock (0700)
   cache per project (memory) · schedule: min(interval, open wants) · compose.py: priority → tie → map
          │ one process per call, own session, killed at its timeout
          ▼
 views.py job: paths · catalog P · source P PLUGIN NAME SECONDS · action P PLUGIN NAME ARG
          ▼
 plugin.py  (supervised by in_process)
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

## The Docker broker

```
 L3 services → L2 sandbox_docker.py ─┬─ BrokerDocker → /run/claude-sandbox/broker.sock (only NAME)
                                     │     → broker.py (root, from /usr/local/lib/claude-sandbox)
                                     │         → Docker API body (create) · checked argv (other ops)
                                     └─ LocalDocker  → your own docker (unix socket only)
```

| Op | Takes |
|---|---|
| `sandbox.create` | name, image, env, mounts, features, ports, network, user, workdir, entrypoint, command, labels, … |
| `sandbox.start/stop/remove/exec/inspect/logs/list` | your own containers only |
| `image.build` | tag, build_args, labels, target; the build context as a tar |
| `image.list`, `image.prune`, `host.info` | — |

## Feature mechanics

| Feature | Where |
|---|---|
| Image build skipped when inputs unchanged | label digest on the image (`image.py`) |
| Docker build cache sized once | `src/orchestration/host/configure-build-cache.sh` |
| Agent user takes the host uid | `entrypoint.sh` (`HOST_UID`) |
| Chat bridge per agent, one event set | `agents/<name>/chat.mjs` → `chat-wire.mjs` |
| Claude retries a failed turn (AGT-67..73) | `agents/claude/chat.mjs` |
| Agent home copies without credentials | `agents/{claude,copilot}/agent.py` (`on_home`) |
| Agent credential-proxy routes | `agents/<name>/host/routes.py`, `host/credentials.py` |
| Plugin build selection | `ENABLED_PLUGINS` build arg |
| token-auth kinds | `plugins/token-auth/<kind>/` (`mint.py`, container side) |
| Demo lock per branch (DEV-80..92) | session daemon, `sessions.demo_locks` |
| Orchestrator tools | `plugins/orchestrator/bin/orchestrator-mcp` → `src/services/delegation` |
| gcp-vm broker | `plugins/gcp-vm/host/broker.py`, one per run |
| VPN services (NetBird, AnyConnect) | `plugins/vpn`: the host mints NetBird's setup key and logs in to AnyConnect (`openconnect --authenticate`), handing the container a key or a cookie in `/run/credentials`; the container's `openconnect` routes only the split networks |
