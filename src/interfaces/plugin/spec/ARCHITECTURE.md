# Architecture of `src/interfaces/plugin`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md). How the components stand together: [the root's](../../../../spec/ARCHITECTURE.md#layers).

## The plugin interface

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  build["image build<br/>install.sh, root"] --> host["host stage, in the run's executor<br/>plugin.py: on_start, after_host_stages"]
  host --> root["container, root<br/>root-init.sh"]
  root --> node["container, node<br/>agent-init.sh"]
  node --> agent["the agent runs"]
  agent --> exit["the run ends, in the run's executor<br/>plugin.py: on_exit"]
```

| Path in `plugins/<name>/` | Runs as | When |
|------|---------|------|
| `plugin.json` | — | the manifest, read before anything else |
| `plugin.py` | you | in the run's executor's container, or without a run in the stack's: `register(api)` |
| `install.sh` | root | image build, if the plugin is enabled |
| `root-init.sh`, `agent-init.sh` | root, `node` | container stages (POSIX `sh`, sourced) |
| `settings.json` | — | merged into the agent's managed policy |
| `bin/`, `tests/` | — | helpers, tests (left out of the image) |
| `web/`'s `index.tsx` | browser | its part of the web UI, bundled with the pages (left out of the image): what it adds to a session's chat, and pages of its own, each shown for a session in a browser tab of its own (`/page#<id>/<plugin>/<page>`); it is given the session's tool calls with what went in and came back |
| `web/`'s `package.json`, `package-lock.json` | — | its web part's own JavaScript dependencies: the web build installs them as the lock file pins them and bundles them into the pages, never in the pages' own `package.json`, and the pages load nothing of them from elsewhere |

| Key of `plugin.json` | |
|---|---|
| `name`, `title`, `description` | what it is called |
| `priority` | its place among the stages, default 50 |
| `enabledBy` | `switch` or `settings` |
| `requiredAgent`, `requiredEnv` | what a run must have |
| `scope`, `section`, `settings`, `authTypes`, `suggest` | its settings: see [Declaring settings](../../driver/spec/ARCHITECTURE.md#declaring-settings) |
| `sibling`, `demo` | its part in the containers beside the sandbox |
| `hostPackages` | Debian packages its host code needs (STK-38) |
| `hostCertificates` | `true`: its hooks read the host's added certificates, in [the run's plan](../../driver/spec/ARCHITECTURE.md#a-runs-plan) (USR-03) |
| `operations` | what it provides, each with what it takes and answers (PLG-68) |
| `events` | for each source with an events function, the names it emits (PLG-68) |

| Image build | |
|---|---|
| Which plugins are in it | the build arg `ENABLED_PLUGINS` |

### `plugin.py` — `register(api)`

| Registration | Runs |
|---|---|
| `on_start`, `after_host_stages`, `on_exit` | in the run's job (one process per run, under the run's executor); handed `run` |
| `credential(name, interval, mint, timeout)` | a timed credential: `mint(run)` as a job for the credentials service, first after the host stages, then every `interval` seconds (CRED-06) |
| `source(name, interval, fn, timeout)`, `action(name, fn)` | in the polling service, a source's calls one at a time in its source's job worker, each action a job; handed `view` |
| `events(source, fn)` | in the polling service, in that source's job worker, after each of its calls that answers where a previous result exists: `fn(previous, current)`, the source's last two results as it returned them, previous kept across a new catalog; with no previous (a restart, a first poll, a new source) no call, that answer a baseline with no events (POLL-40, POLL-41, PLG-69), returns `[{name, branch, fields}]`; the names its manifest declares for the source alone are sent (POLL-42) |
| `map(jq)` | by the view's composer, over lower-priority plugins' items |
| `command`, `server`, `on_status` | as jobs: a page command or server by the run's executor, with its token as `plugin:<name>@<run>` (SVC-67), for the services' helpers below; a status command by the stack's executor, for the polling service (POLL-44) |
| `provide_token(type, mint, gives?, answers=…)` | through the token interface: a job of the credentials service per mint, its answer reused for the time it gives (CRED-11, CRED-12) |
| `provide(name, fn)` | an operation its manifest declares (`forge.create-branch`, `forge.merge`, say; PLG-55, PLG-68), registered as the plugin's action of that name: run by the polling service when the driver asks `views.provided` (see [The provider interface](#the-provider-interface)) |

`run`, as `plugin:<name>@<run>`:

| Service | Helper | |
|---|---|---|
| sandbox | `pass_env`, `pass_value`, `pass_feature`, `pass_build_arg` | to the run's container and image |
| | `pass_files(container_dir, files)` | PLG-70 |
| | `pass_volume(volume, container_dir, read_only=False)` | a volume a service handed it, `plugin/<plugin>/<RUN_ID>/<name>` say (PLG-71) |
| | `pass_data_dir` | the project's data directory (SBX-09) |
| | `plugin_volume(name)`, `workspace_mirror` | a volume of its own (SBX-37); the mirror |
| | `sibling_pass`, `plugin_siblings`, `plugin_spec` | for the containers beside the sandbox |
| | `runtime(op, args)` | the [runtime port](../../../orchestration/spec/ARCHITECTURE.md#the-runtime-port), [within limits](../../../services/sandbox/spec/ARCHITECTURE.md#what-a-plugin-may-ask) |
| | `register_container(spec)` | a container tied to the run's session (SBX-13, SBX-14) |
| | `start_process(name, command, serves=port)` | a program that outlives the hook, in a container of its own (SBX-38, SBX-39) |
| credentials | `put_credential(name, data)`, `remove_credential(name)` (CRED-02, CRED-03), `token`, `has_token` |
| plugin data | `data.put`, `data.get`, `data.list`, `data.remove`, `data.append` (DATA-02, DATA-03), `data.runs` (which of the plugin's runs are open, DATA-13) |
| agent | `agent_home_spec`, `agent_auth_provide` |
| credential proxy | `credential_proxy_serve` |
| delegation | `delegation_serve` |
| none (the run job's own) | `config`, `die`, `env`, nothing of the tokens: a process it starts with `start_process` finds its own |

| Else | |
|---|---|
| `view`, as `plugin:<name>` | `config`, `env`, `repo`, `token`, `data`, `note` |
| the agent stage's shell | `agent_brief`, `agent_mcp_server`, `agent_mcp_tool_limit`, `agent_launch_wrap`, `agent_identity` |

### The token interface

```mermaid
sequenceDiagram
  participant C as consumer: run.token, view.token
  participant S as credentials service
  participant P as provider: provide_token
  C->>S: token(type, which)
  S->>S: the providers enabled in the request's configuration
  alt an earlier answer still counts (CRED-12, CRED-15)
    S-->>C: that token
  else
    S->>P: a job
    P-->>S: token, how long it may be reused
    S-->>C: token, or none and why
  end
```

### The provider interface

PLG-55, PLG-57, PLG-58, PLG-68:

```mermaid
sequenceDiagram
  participant D as driver
  participant P as polling service
  participant G as provider: api.provide
  D->>P: views.provided(project, name, arg)
  alt one enabled provider
    P->>G: its action of that name, a job (POLL-18)
    G-->>P: answer
    P-->>D: the fields its manifest declares
  else none, or several
    P-->>D: "nothing provides it", or an error naming them
  end
```

| Operation | Takes | Answers |
|---|---|---|
| `forge.create-branch` | `{name}` | `{created, message}` |
| `forge.merge` | `{number, base}` | `{merge_commit, message}` |

### The project's view

| A source returns | Shown as |
|---|---|
| `lists` | sections of items on the project's panel |
| `run_items`, `session_items`, `live` | items on a run's session row |
| `branches`, `branches_error` | the start box's branches; the one marked `default` is the repo's default branch, which a driver takes as a session's target where its run's record marks the target as the default branch |
| `notes` | why there is nothing to list |
| `on_status` | a status command |

| Part of an item | |
|---|---|
| `title`, `url` | always |
| `ref?`, `note?`, `status?`, `status_text?`, `icon?`, `start?`, `branch?` | as they apply |
| `on_delete?` | `{action, arg, option?, ask?}`: `option` a button of the delete dialog (PLG-66), else `ask` a Yes/No question |
| anything else | kept, for the client that knows it (PLG-23) |
