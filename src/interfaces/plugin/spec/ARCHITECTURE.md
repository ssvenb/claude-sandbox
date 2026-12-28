# Architecture of `src/interfaces/plugin`

How `src/interfaces/plugin` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## The plugin interface

| Path in `plugins/<name>/` | Runs as | When |
|------|---------|------|
| `plugin.json` | — | the manifest, read before anything else |
| `plugin.py` | you | in the run's executor's container, or without a run in the user's: `register(api)` |
| `install.sh` | root | image build, if the plugin is enabled |
| `root-init.sh`, `agent-init.sh` | root, `node` | container stages (POSIX `sh`, sourced) |
| `settings.json` | — | merged into the agent's managed policy |
| `bin/`, `tests/` | — | helpers, tests (left out of the image) |
| `web/`'s `index.tsx` | browser | its part of the web UI, bundled with the pages (left out of the image): what it adds to a session's chat, and pages of its own, each shown for a session in a browser tab of its own (`/page#<id>/<plugin>/<page>`); it is given the session's tool calls with what went in and came back |
| `web/`'s `package.json`, `package-lock.json` | — | its web part's own JavaScript dependencies: the web build installs them as the lock file pins them and bundles them into the pages, never in the pages' own `package.json`, and the pages load nothing of them from elsewhere |

**Manifest keys:** `name`, `description`, `title`, `priority` (default 50), `enabledBy` (`switch`\|`settings`), `requiredAgent`, `requiredEnv`, `sibling`, `scope`, `section`, `settings` (a setting, or a list's `items` or an object's `fields`, may give `keysFrom`, which the catalog resolves into `keys`: see [Settings](../../driver/spec/ARCHITECTURE.md#declaring-settings)), `demo`, `authTypes`, `suggest`, `hostPackages` (the Debian packages its host code needs, STK-05), `hostFiles` (the user's files its hooks read, each `{env, default, kind}`, [in the run's plan](../../driver/spec/ARCHITECTURE.md#a-runs-plan), USR-03), `operations` (the operations the plugin provides, each with what it takes and answers: PLG-68) and `events` (for each source with an events function, the event names it emits: PLG-68).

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
| `provide(name, fn)` | an operation its manifest declares (`forge.create-branch`, `forge.merge`, say; PLG-55, PLG-68), registered as the plugin's action of that name: run by the polling service when the driver asks `views.provided` (see [The provider interface](#the-provider-interface)) |

`run` offers, each a call of the service that owns it on the service interface as `plugin:<name>@<run>`:

| Service | Helpers |
|---|---|
| sandbox | `pass_env`, `pass_value`, `pass_files(container_dir, files)` (PLG-70), `pass_volume(volume, container_dir, read_only=False)` (a volume a service handed it, by its name, a text such as `plugin/<plugin>/<RUN_ID>/<name>`, PLG-71), `pass_data_dir` (the project's data directory, a volume the sandbox service names, makes where missing and mounts, SBX-09), `pass_feature`, `pass_build_arg`, `sibling_pass`, `plugin_siblings`, `plugin_spec`, `workspace_mirror` (the mirror, a volume), `plugin_volume(name)` (a volume of the plugin's for the run, SBX-37), `runtime(op, args)` (an operation of the [runtime port](../../../orchestration/spec/ARCHITECTURE.md#the-runtime-port), but [none on networks, volumes or secrets and no stream](../../../services/sandbox/spec/ARCHITECTURE.md#what-a-plugin-may-ask), SBX-11, SBX-12, SBX-40, SBX-41, SBX-43), `register_container(spec)` (a container tied to the run's session, `outbound: True` in it for a way out, SBX-13, SBX-14), `start_process(name, command, serves=port)` (a program of the plugin's that outlives the hook, in a container of its own, which the agent reaches at the plugin's name with the secret under `/run/claude-sandbox`, SBX-38, SBX-39) |
| credentials | `put_credential(name, data)`, `remove_credential(name)` (CRED-02, CRED-03), `token`, `has_token` |
| plugin data | `data.put`, `data.get`, `data.list`, `data.remove`, `data.append` (DATA-02, DATA-03), `data.runs` (which of the plugin's runs are open, DATA-13) |
| agent | `agent_home_spec`, `agent_auth_provide` |
| credential proxy | `credential_proxy_serve` |
| delegation | `delegation_serve` |
| none (the run job's own) | `config`, `die`, `env`, nothing of the tokens: a process it starts with `start_process` finds its own |

There is no `pass_mount`, no `pass_socket` and no `pass_port`: a hook knows no path or port of the host. There is no `register_credential` and no `credentials_dir`: a plugin puts, removes or declares its credentials, and the credentials service alone writes `/run/credentials`.
`view` offers `config`, `env`, `repo`, `token`, `data` and `note`, as `plugin:<name>`.

The agent stage adds the agent-service helpers `agent_brief`, `agent_mcp_server`, `agent_mcp_tool_limit`, `agent_launch_wrap` and `agent_identity`.

### The token interface

```
 consumer plugin                                   provider plugin             
   run.token(type, which) · run.has_token(type)      api.provide_token(type, mint, gives?, answers=…)
   view.token(type)                                     │
          │                                             │
          ▼                                             ▼
   credentials service (L3, its daemon)  ── only providers enabled in the request's configuration answer
          │                                  (a run's: its role · a view's: without a role);
          │                                  each mint a job, its answer reused for the time it gives,
          │                                  per configuration (CRED-12, CRED-15)
          ▼
   a token, or None + why  →  a timed credential's mint (api.credential) → /run/credentials/<name> (ro)
```

### The provider interface

A plugin declares the operations it provides in its manifest (`operations`, PLG-68) and provides them,
so that a driver asks for one by its name alone and uses a plugin's work without naming the plugin
(rule 1); the core declares none (PLG-55). The forge operations, which a forge's plugin declares, are the first:

| Operation | Takes | Answers |
|---|---|---|
| `forge.create-branch` | `{name}` | `{created, message}` |
| `forge.merge` | `{number, base}` | `{merge_commit, message}` |

```
 provider plugin                                  driver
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
(`plugins.<name>`), as a string literal in the code under `src/`, `drivers/` or the pages' `src/`; comments,
docstrings and test code may name them, until step 6.1 of [stage 6](../../../../spec/ARCHITECTURE.md#stage-6) puts one check of every name in its place (CMP-07).

### The project's view

| A source returns | Shown as |
|---|---|
| `lists` | sections of items on the project's panel |
| `run_items`, `session_items`, `live` | items on a run's session row |
| `branches`, `branches_error` | the start box's branches; the one marked `default` is the repo's default branch, which a driver takes as a session's target where its run's record marks the target as the default branch |
| `notes` | why there is nothing to list |
| `on_status` | a status command |

An item is `{title, url, ref?, note?, status?, status_text?, icon?, start?, on_delete?, branch?}`. A source may
return other keys, and items other fields, beside these: the view keeps all of it, and each client takes what it
needs (PLG-23).
An item's `on_delete` is `{action, arg, option?, ask?}`: `option` is the label of a button of its own in the delete dialog (PLG-66); without one, `ask` is the question of a Yes/No notice of its own.

## Feature mechanics

| Feature | Where |
|---|---|
| Plugin build selection | `ENABLED_PLUGINS` build arg |
