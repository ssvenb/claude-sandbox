# Architecture of claude-sandbox

How the sandbox is built. What it must do is in [REQUIREMENTS.md](REQUIREMENTS.md); how to start, in [README.md](README.md).
[tests/test_architecture.py](tests/test_architecture.py) and [tests/test_manifests.py](tests/test_manifests.py) hold the code to these rules.
[spec/test_spec.py](spec/test_spec.py) holds the requirements' formal model to the requirements' text ([The requirements' formal model](#the-requirements-formal-model)).

## Rules

**Core and extensions**
1. **The core is plugin-agnostic** (`src/`, `drivers/`, `agents/`, `run.sh`, `Dockerfile`, `web/`). It starts a run with no plugin at all, and reads, runs or names nothing of a plugin's.
2. **Plugins are independent of each other.** They share only core mechanisms; `priority` orders stages but is not a dependency, so a manifest has no `requires`, `provides` or `conflicts`.
3. **Adding a plugin, agent or driver changes nothing in the kernel** (`plugins/<name>/`, `agents/<name>/`, `drivers/<name>/`). The kernel changes only for a mechanism every plugin or agent may use.
4. **The core and the installers are driver-agnostic** (`src/`, `install.sh`, `install-host.sh`). They install what each `driver.json` declares, in one place for all drivers.
5. **What several plugins need belongs to the core.** The core can provide shared variables to every stage when several plugins use them; it declares them itself (`src/interfaces/driver/host/kernel.json`, `STAGE_ENV` in `tests/test_architecture.py`).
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

21. **A plugin's host side is `plugin.py` alone.** A plugin with `host.sh` or `web.sh` is refused.
22. **What a plugin has for the agent goes through the agent service** (`src/services/agent`).
23. **Long-lived credentials never enter the container.** Short-lived tokens are minted on the host and mounted read-only (`/run/credentials`).
24. **A plugin gets another's tokens only through the token interface**, which names neither plugin; with no provider it goes on without.
25. **Plugin files are root-owned and read-only in the image** (`/opt/plugins`; `bin/` 555, the rest 444). They are guardrails, not a boundary.
26. **Never set an agent's `userEmail` to an address you don't control.**

**Services**

27. **The polling service is the one place a project's sources run** (`src/services/poll`). It knows no plugin.
28. **The broker takes typed operations, never a `docker` command line** (`src/broker`). Its one client is layer 2.
29. **Secrets never appear on a command line.** Container env goes in the API body or on stdin.
30. **The web server has its own three layers** (`drivers/web`: `api/` → `domain/` → `infra/`). Modules are referenced by module name, and `async` stays at the edge.
31. **Container scripts use the standard library only.** Host code runs in the uv environment (`pyproject.toml`, `uv.lock`).

**The requirements' formal model** (see [The requirements' formal model](#the-requirements-formal-model))

32. **The requirements' meaning lives in the model alone** (`spec/<area>/*.tla`, TLA+). The glue (`spec/*.py`) reads the markdown, hashes, runs TLC and reports; it decides nothing about what a requirement means. The model names no code of the sandbox, so it outlives a change of the languages the sandbox is written in.
33. **Every clause names its requirement as `ID@HASH`.** Every requirement in a modelled section has a clause or an `@unmodelled` mark with its reason.
34. **A requirement and its clause change in one pull request.** The hash fails CI otherwise. A contradiction the model finds is fixed in the text, with the user, never by bending the model.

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
 ║   · declarations) · container/: shell     ║  ║  ┌─────────────────────────────┐  ║     │
 ║                                           ║  ║  │ agents/claude agents/copilot│  ║     │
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
 ║ │    stage.py: a run's host stage as a process, alive while the run is (plugin.py hooks in it,        │ ║
 ║ │      the agent's bash in its one shell)                                                             │ ║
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
 session daemon   ~/.local/state/claude-sandbox/sessions/daemon.sock ─── holder.py, one per session
   └─ a run as a process of its own: its host stage (stage.py), its image, its container
 polling service  ~/.local/state/claude-sandbox/poll/daemon.sock
   └─ one process per call: the driver interface's job (a project's catalog; one source; one action)
      on the project's configuration without a role, under its plugin's timeout
```

The session daemon and the polling service are started on demand and exit a minute after their last client.

### The session daemon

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

There are two kinds of session: a *chat* (on pipes, conversation understood) and a *terminal* (raw bytes, kept by the holder).

## How a run boots

```
run.sh (host: drivers/cli → the driver interface, src/interfaces/driver/host/runs.py, Python)
  ├─ loads the project's file, resolves the agent and the enabled plugins, validates config + capabilities
  ├─ the host stage (the sandbox service's stage.py: one process, with stage.sh as its one bash, alive until the
  │  container is gone; the on_exit hooks, Python and bash, run then)
  │    ├─ the agent's home.sh, each enabled plugin's host stage in priority order (its plugin.py's on_start hooks, in
  │    │  this process), then the agent's host.sh, add to the sandbox's spec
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
| `install.sh` | root | image build |
| `home.sh`, `host.sh` | you | host, before / after every plugin's host stage |
| `agent-init.sh`, `launch.sh` | `node` | container, before the plugins' agent stage / last |
| `chat.mjs` | `node` | the chat bridge, speaking `chat-wire.mjs` |
| `after-sign-in.sh`, `forget-run.sh` | you | after a sign-in / once a run is deleted |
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

**Manifest keys:** `name`, `description`, `title`, `priority` (default 50), `enabledBy` (`switch`\|`settings`), `requiredAgent`, `requiredEnv`, `sibling`, `scope`, `section`, `settings`, `demo`, `authTypes`, `retired`, `suggest`.

### `plugin.py` — `register(api)`

| Registration | Runs |
|---|---|
| `on_start`, `after_host_stages`, `on_exit` | in the run's host stage; handed `run` |
| `source(name, interval, fn, timeout)`, `action(name, fn)` | in the polling service; handed `view` |
| `tie(jq)`, `map(jq)` | by the view's composer, over lower-priority plugins' items |
| `command`, `server`, `on_status` | by the web server |
| `provide_token(type, mint, gives?, answers=…)` | through the token interface |

`run` offers `pass_env`, `pass_value`, `pass_mount`, `pass_feature`, `pass_port`, `pass_build_arg`, `sibling_pass`, `plugin_siblings`, `plugin_spec`, `agent_home_spec`, `workspace_mirror`, `sandbox_docker`, `register_credential`, `credential_proxy_serve`, `delegation_serve`, `agent_auth_provide`, `config`, `token`, `has_token`, `die` and `env`.
`view` offers `config`, `env`, `repo`, `token` and `note`.

The agent stage adds the agent-service helpers `agent_brief`, `agent_mcp_server`, `agent_mcp_tool_limit`, `agent_launch_wrap` and `agent_identity`.

### The token interface

```
 consumer plugin (github)                          provider plugin (token-auth)
   run.token(type, which) · run.has_token(type)      api.provide_token(type, mint, gives?, answers=…)
   view.token(type)                                     │
          │                                             │
          ▼                                             ▼
   credentials service: tokens.py (L3)  ── only providers enabled in the request's configuration answer
          │                                 (a run's: its role · a view's: without role, pollTokens)
          ▼
   a token, or None + why  →  register_credential → /run/credentials/<name> (ro)
```

### Settings

```
 system   ~/.config/claude-sandbox/settings.json
   └─ group    ~/.config/claude-sandbox/groups/<name>.json
        └─ project  ~/.config/claude-sandbox/projects/<name>.json
 role     ~/.config/claude-sandbox/roles.json  →  groupSettings.<group>
          ───────────────────────────────────────────────────────────
          laid side by side (scopes.py); a key in another layer's file is refused
```

Every setting is declared by its owner (`plugin.json`, `agent.json`, `kernel.json`) with a `scope` and a `section`, and no two owners read the same variable.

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

## The requirements' formal model

What the requirements in REQUIREMENTS.md and SECURITY.md say, for selected areas, as a model that
TLC checks for contradictions, unreachable triggers, gaps and redundancy (SPEC-01..SPEC-23). It
represents the specification, not the system: it tests no code. The markdown stays the source of
truth; the model follows it.

```
 REQUIREMENTS.md, SECURITY.md ─── text of each requirement ── normalized, hashed (SPEC-01..03)
                                                                    │ ID@HASH
 spec/<area>/<Module>.tla ─── @section, @req, @unmodelled, @waive, @assume ──► spec/test_spec.py
   clauses, outcomes, steps, bounds (spec/<area>/<Module>.cfg)                    │ drift checks
                                                                                  ▼
                                                    TLC (tla2tools.jar, pinned) ──► findings by ID
```

| Path | What |
|---|---|
| `spec/<area>/<Module>.tla` | an area's model: the sections it covers, a clause per requirement, the outcomes, the domain's assumptions, the steps |
| `spec/<area>/<Module>.cfg` | TLC's configuration: the constants that bound the model |
| `spec/requirements.py` | reads the markdown: each requirement's ID, text, normalized text and hash (SPEC-01..SPEC-03); step 2's test links reuse it |
| `spec/test_spec.py` | the glue: holds each model to the text (SPEC-05, SPEC-08, SPEC-12..SPEC-16, SPEC-22), runs TLC within its time limit (SPEC-23) and names its findings by ID (SPEC-17..SPEC-21) |

The installer's model, the pilot, is `spec/installer/Installer.tla` (SPEC-09).

### A requirement's hash

A requirement's text is the words after its ID on its bullet line, plus the content of a fenced code
block right after it (INST-39's JSON); an indented note under the bullet is not part of it. The
text is put in Unicode NFC, each run of whitespace becomes one space, none is left at either end, and
the hash is the first 12 lowercase hex digits of the SHA-256 of that, in UTF-8. Nothing else is
normalized: markup stays as written, so a changed link or backtick changes the hash (SPEC-02). A reference is `ID@HASH` (`INST-25@3f9a1c2b7d10`).

The definition is language-neutral on purpose: step 2 links tests to requirements the same way
(`@pytest.mark.req("INST-25@3f9a1c2b7d10")`, and a vitest helper taking the same string), and a link
whose hash is no longer its requirement's is suspect. A reader in another language implements the
three steps above; `spec/test_spec.py` keeps texts with their known hashes, which such a reader's
tests reuse, so the readers cannot drift apart.

### How a model is written

The glue reads annotations: TLA+ comments, one per line, in the module.

| Annotation | Means |
|---|---|
| `\* @section REQUIREMENTS.md: Installation and running › install-host.sh` | a modelled section, by file and heading path; every requirement under it, subsections included, needs a clause or a mark |
| `\* @req INST-25@3f9a1c2b7d10` | the definition right below, named after the ID (`INST_25 ==`), is that requirement's clause |
| `\* @unmodelled INST-76@<hash>: a standalone fact, cannot conflict` | the requirement is left out of the model, for that reason |
| `\* @waive redundant INST-62@<hash>: <reason>` | a redundancy that is meant (SPEC-21) |
| `\* @waive gap <Outcome>: <reason>` | situations where an outcome may stay undecided, above the condition that excludes them from `MustDecide` (SPEC-21) |
| `\* @assume <Name>: <reason>` | a fact about the domain, not a requirement, so with no ID (installing the Sysbox package restarts Docker); the glue lists every one on each run |

The model's parts:

- **The state** is a situation, in small finite domains: the host (containers running, systemd, a
  user session, polkit, python3, NAME's home, the build cache daemon.json keeps), the checkout (its
  directory, its content), install.sh's environment, what the installers left (the environment
  file's lines, the units and their commands, the launchers, daemon.json, Sysbox, project files),
  and the last step with the demands its clauses made.
- **The steps** (`Next`) are what happens to a host: a run of install.sh or install-host.sh with
  arguments from the bounded domain, a host service starting, and a change between runs (containers
  start or stop, the environment changes, the checkout moves or is pulled).
- **A clause** is a record: `applies`, its requirement's When (the step), While (a state), Where (an
  argument or feature) and If (an unwanted condition) as one predicate of the step; and `demands`,
  a set of `[outcome |-> o, value |-> v]`. Outcomes are abstract named values (`envFileWritten`,
  `unitRestarted`, `daemonJsonChanged`, `exitStatus`), never code. A step's outcome is the value its
  demands agree on.
- **The checks** are TLA+ definitions over the recorded demands: `NoContradiction` (no two applying
  clauses demand different values of an outcome, SPEC-17) and `Decided` (every outcome
  `MustDecide` names for the step is demanded, SPEC-19) are invariants. `Applies(id)` (SPEC-18) and
  `Adds(id)` (a demand of the clause no other applying clause makes, SPEC-20) are witnesses: for
  each clause the glue writes a wrapper module that asks TLC for the invariants `~Applies(id)` and
  `~Adds(id)`, and runs TLC with `-continue`. A clause whose invariant TLC never breaks is
  unreachable or redundant.
- **The bounds** are the `.cfg`'s constants and a state constraint on a behaviour's length (the
  pilot: a run, a change, a run again). TLC explores every state within them (SPEC-06).

On a finding the glue names its kind, the requirement IDs (taken from the demands TLC printed), the
outcome and the values first, then TLC's trace: the situation and the steps that reach it.

### In CI

The `spec` job of `.github/workflows/tests.yml` runs when REQUIREMENTS.md, SECURITY.md, `spec/**` or
the workflow changes (SPEC-10). It sets up Java, downloads `tla2tools.jar` of a pinned TLC release,
checks it against the SHA-256 pinned beside the version in the workflow, and runs
`uv run pytest -q -rs spec` with `TLA2TOOLS_JAR` pointing at it. The glue stops TLC after 10 minutes
and fails, asking for smaller bounds (SPEC-23). Without the jar the TLC tests fail
rather than skip, so the job cannot pass without checking. `spec/test_spec.py` is written like
`tests/test_architecture.py`: its docstring states the rules, each test names one in a sentence, and
a test shows that a break of each rule (a stale hash, an unknown ID, a missing clause, a seeded
contradiction) would be reported.

### Adding an area

1. Write `spec/<area>/<Module>.tla` and its `.cfg`, with an `@section` line for each heading it covers.
2. Give each requirement under those headings a clause, or an `@unmodelled` mark with its reason.
   Declare the outcomes, `MustDecide`, the assumptions and the bounds.
3. Add a requirement naming the area's sections, as SPEC-09 does for the installer.
4. Run the check. Every contradiction, unreachable trigger, gap or redundancy it finds is put to the
   user and fixed in the text; only a gap or redundancy that is meant gets a waiver.

The glue finds every `spec/*/*.tla` itself: neither it nor the workflow changes for a new area.

## Feature mechanics

| Feature | Where |
|---|---|
| Image build skipped when inputs unchanged | label digest on the image (`image.py`) |
| Docker build cache sized once | `src/orchestration/host/configure-build-cache.sh` |
| Agent user takes the host uid | `entrypoint.sh` (`HOST_UID`) |
| Chat bridge per agent, one event set | `agents/<name>/chat.mjs` → `chat-wire.mjs` |
| Claude retries a failed turn (AGT-67..73) | `agents/claude/chat.mjs` |
| Agent home copies without credentials | `agents/{claude,copilot}/home.sh` |
| Agent credential-proxy routes | `agents/<name>/host/routes.py`, `host/credentials.py` |
| Plugin build selection | `ENABLED_PLUGINS` build arg |
| token-auth kinds | `plugins/token-auth/<kind>/` (`mint.py`, container side) |
| Demo lock per branch (DEV-80..92) | session daemon, `sessions.demo_locks` |
| Orchestrator tools | `plugins/orchestrator/bin/orchestrator-mcp` → `src/services/delegation` |
| gcp-vm broker | `plugins/gcp-vm/host/broker.py`, one per run |
