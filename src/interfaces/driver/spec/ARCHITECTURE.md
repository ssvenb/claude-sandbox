# Architecture of `src/interfaces/driver`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../../spec/ARCHITECTURE.md#layers).

<a id="jobs-and-their-executors"></a>
## Jobs and their executors

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  svc["a service:<br/>names a job's kind and arguments"] -- "jobs: a stream that the<br/>executor opened (JOB-05)" --> exe["job executor<br/>host/executor.py"]
  exe --> sup["a supervisor for each job"]
  sup --> job["views.py job KIND ARGS…:<br/>plugin and agent code"]
```

```mermaid
sequenceDiagram
  participant S as service
  participant X as job executor
  participant J as job
  X->>S: jobs, its first request
  S-->>X: {"start": {id, kind, args, input?, env?, tokens, timeout?}}
  X->>J: started, in a session of its own
  S-->>X: {"say": {id, line}}, for a worker
  J-->>X: what it prints
  X->>S: job(id, out, err, exit or error, last), 1 MiB at most
  alt no longer wanted, at its timeout or past 64 MiB
    X->>J: killed, with all it started (SVC-42, SVC-43)
  end
```

| Executor | Identity | Container | Runs |
|---|---|---|---|
| a run's | `executor@<run>` | its own, started by the sandbox service (SBX-32) | the run's hooks, mints, providers, page commands and servers |
| the stack's | `executor` | `jobs` (JOB-03) | what runs without a run, and each run's plan |

The two ops, for executors alone (SEC-147):

| Op | Takes → answers |
|---|---|
| `jobs` | `running?`: the ids of the jobs it kept while the service was away (JOB-08), left out where there are none → a stream, whose events are `{"start": {id, kind, args, input?, env?, tokens, timeout?}}`, `{"say": {id, line}}` and `{"end": <id>}`; `refused` where they name a run's job the service has given up (JOB-14); `conflict` where one of its identity is connected (JOB-10) |
| `job` | `id`, and any of `out`, `err` (a part of what it printed, in base64), `exit` (its status, an integer; -N: killed by signal N) or `error` (`{kind, message}`: killed at its timeout, `timeout`; past 64 MiB, `too_large`; not started, `bad_request`), and `last` (`true`: the job is over) → nothing |

| Kind of job and its arguments | For | Executor | As | Lives |
|---|---|---|---|---|
| `plan`, without arguments; its input JSON, `{args, env, directory?, effort?, record}` ([a run's plan](#a-runs-plan)) | sandbox | the stack's | nobody: no token, no environment of a run's | 60 s |
| `settings`, without arguments: a worker of core code that [checks what a driver reads and saves](#the-settings-worker) (USR-19) | sandbox, credentials | the stack's | nobody: no token, no environment | as long as the service |
| `stage RUN`: the run's job, its hooks (SBX-01) | sandbox | the run's | the job itself as `agent:<name>@<run>`; handed a token for the agent and each plugin | the run; kept when the service goes (JOB-08) |
| `page-command PLUGIN NAME [ARG]` (SBX-22), in an empty directory of its own under `/tmp`, which goes with it | sandbox | the run's | `plugin:<name>@<run>` | 20 s |
| `page-server PLUGIN` (SBX-23) | sandbox | the run's | `plugin:<name>@<run>` | the run, kept when the service goes |
| `mint plugin\|agent OWNER CREDENTIAL` (CRED-06) | credentials | the run's | `plugin:<name>@<run>`, `agent:<name>@<run>` | its timeout |
| `provide PLUGIN TYPE WHICH`, `gives PLUGIN TYPE` (CRED-11) | credentials | the run's | `plugin:<name>@<run>` | 30 s |
| `view-provide PROJECT PLUGIN TYPE WHICH`, and the `catalog` it needs | credentials | the stack's | `plugin:<name>`; `catalog` nobody | 30 s |
| `credential-provider PATH OPTIONS` (CPX-03), `OPTIONS` as JSON; its input the [authentication its options name](../../../services/credproxy/spec/ARCHITECTURE.md#a-providers-authentication), if any | credproxy | the run's | whoever served the route | 30 s |
| `google-check ENTRY`, the entry as it would be minted with its input: what Google says to it (AUTH-44) | credentials | the stack's | nobody: no token | 55 s |
| `catalog PROJECT` (POLL-10) | poll | the stack's | nobody: no token | 30 s |
| `action PROJECT PLUGIN NAME ARG` (POLL-10) | poll | the stack's | `plugin:<name>` | 30 s |
| `status PROJECT PLUGIN`, the change as JSON its input (POLL-44) | poll | the stack's | `plugin:<name>` | 60 s |
| `suggest PLUGIN GROUP`, the setting's value its input (POLL-45) | poll | the stack's | `plugin:<name>` | 60 s |
| `worker PROJECT PLUGIN SOURCE`: a source's job worker (POLL-10) | poll | the stack's | `plugin:<name>` | while a want names the source |
| `agents`, without arguments: the names of the agents there are, before each agent's `agent-forget` (AGS-12) | agent | the stack's | nobody: no token | 60 s |
| `agent-signed-in AGENT`: whether the agent service keeps a login, and [in a container](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) whether the agent's program takes it (AGS-16, AGS-17) | agent | the stack's | `agent:<name>` | 60 s |
| `agent-suggest AGENT`, `agent-models AGENT GROUP`, `agent-forget AGENT RUN_ID` (AGS-11, AGS-12) | agent | the stack's | `agent:<name>` | 60 s |
| `watch`, without arguments: a worker of core code that [tells of changes and gives entries](#the-worker-watch) (USR-04, USR-05, USR-09) | poll, credentials, credproxy, sandbox (USR-13) | the stack's | nobody: no token, no environment | as long as the service |
| `agent-sign-in AGENT`: has [the sign-in's container](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) started, prints what an image's build says and then the link, takes the code as a `say` or, of an agent that shows one itself, prints it with the link, hands the login to the agent service (USR-23), then runs the after-sign-in hooks (AGS-11, AGS-16) | agent | the stack's | `agent:<name>` | until the sign-in ended, or another one |

| A job's | |
|---|---|
| directory | of its own below `/tmp`, gone with it: the jobs that read settings, and `page-command` |
| environment | with a run: the run's; without one: the executor's (SVC-44) |
| settings | `SANDBOX_SETTINGS_DIR`, whose `auth.json` has the entries its configuration names alone (AUTH-24) |
| a worker's first line | `{"ready": true}` |
| a page server's input; first line | its port and secret (SEC-114); `{"host", "port"}` |
| processes, once it ended | SIGTERM, and 5 s (JOB-11) |
| exit hooks | 60 s (SBX-05) |

| Holds supervisors (SVC-82) | |
|---|---|
| `host/executor.py` | one for each job |
| `src/interfaces/plugin/host/api.py`, `in_process` | one for a call within a job |

### An executor that loses a service

JOB-07, JOB-08, JOB-12 to JOB-14:

| What the executor meets | Means | It |
|---|---|---|
| the kind `refused`, from a sandbox service that has proven itself | its job was taken as ended (JOB-12), or the service lost its state | stops trying, kills its jobs and what they started, exits with status 1, saying why |
| no answer, a connection that ends, no proof or a wrong one, `conflict` (JOB-10) or another kind | the service is away, or not the user's | keeps the run's job and page servers, tries again every second (JOB-08) |
| `refused` from another service | the run is not open there yet, or no more | tries again every second (JOB-05) |

### What the stack's executor has

JOB-03, SEC-124, SEC-129, each read-only at `/run/stack/`:

| | |
|---|---|
| `executor.token` | its token |
| `environment` | the environment file |
| `certificates` | those added to the host by hand (STK-37) |
| what the user has entered | asked for, never mounted (SEC-147) |

<a id="the-worker-watch"></a>
### The worker `watch`

USR-04, USR-05, USR-09: what one service has to know of what the others keep. One for each service that asks.

```mermaid
sequenceDiagram
  participant S as a service
  participant W as worker watch
  participant K as the service that keeps it
  S->>W: watch, seen: the versions it read
  W->>K: changes, login_changes: a stream
  K-->>W: each name's version, then each other one
  W-->>S: changed, also at once where seen is another
  S->>S: drops what it derived, runs again a job under way
  Note over W,K: a stream that ends is opened again every 0.5 s
  Note over S,W: without an executor the service goes on with what it has
```

| Name | Kept by |
|---|---|
| `system`, `roles`, `group:<name>`, `project:<name>` | sandbox service |
| `auth:<entry>` | credentials service |
| `login:<agent>` | agent service |

| The service says | The worker prints |
|---|---|
| | `{"ready": true}`, first |
| `{"watch": [name, …], "seen"?: {name: version}, "as"?: {name: token}}`: watches these too, on top of those it watches already; `as`: the token by which a name's service is asked, an agent's for its login | `{"changed": name, "version": version}` each time one is another. With `seen`, also at once for each name of `watch` whose version is not the one given, or that `seen` lacks; without it, for later changes alone |
| `{"look": name}` | `{"look": name, "version": version}`: as it is now, or `error` |
| `{"get": entry}` | `{"get": entry, "entry": {…}, "files": {field: base64}, "version", "google"?: {provider, token}}`: the authentication as it is now, to mint with; what each of its files holds, by the field's name without `File` (AUTH-03); `google`, for one [on the sandbox's own identity](#federated-google-credentials). Else `{"get": entry, "error": why}` |
| `{"get": entry, "token": true}` | `{"get": entry, "token": base64, "version"}`: the token signed for it alone (USR-13); `error` where it has a credential file of its own by now, or nothing is signed for it |

| | |
|---|---|
| A version | a JSON value, another once the thing was saved again or a token signed anew (AUTH-39); `null`: there is none |

<a id="the-settings-worker"></a>
### The worker `settings`

USR-19, SEC-126: one each for the sandbox and the credentials service.

```mermaid
sequenceDiagram
  participant D as driver
  participant S as sandbox or credentials service
  participant W as worker settings
  D->>S: settings: read, save, remove, file
  S->>W: the same, with held: all it keeps
  W->>W: checks, layers, masks (settings_job.py)
  W-->>S: ok or error, and keep
  alt another save came in between
    S->>W: asked again, with what is held now
  else
    S->>S: keeps it, whole
    S-->>D: ok or error
  end
```

| The service says, with `id`, `of` (`settings` or `authentications`: which of the two asks) and `held` (what it keeps) | The worker prints, with the `id` |
|---|---|
| `{"read": what}`: `system`, `group:<name>`, `project:<name>`, `roles` | `{"ok": its content}`; `not_found` where there is none |
| the same of `projects`, `groups` | of `projects` `{<project>: <the group it names, "" for none>}`, of `groups` `{<group>: <the agent its runs take>}`, in their order |
| the same of `auth` | `{"config", "files"}`: the entries, with `(saved, not shown)` for each field but those that the entry's own type declares as no secret; `{<entry>: {<field>: {kind, size, modified}}}` for each file in place |
| `{"save": what, "value"}`: a name as `read` has it, `auth`, or `role:<name>`, that role alone put among the roles | `{"ok": true, "keep": …}`, or `{"error": {kind, message}}`; `too_large` where it would hold more than 640 KiB of its own |
| `{"remove": what}`: `group:<name>`, `project:<name>`, `role:<name>`, or `file:<entry>/<field>`, an authentication's file | the same; `not_found` where there is none |
| `{"file": [entry, field], "data": base64}` | the same, for an authentication's file (AUTH-20, AUTH-43, AUTH-47) |

| `keep` of | |
|---|---|
| the sandbox service | `{<name>: what it is to hold, null for gone}` |
| the credentials service | `{entries, renamed?}`, or `{files: {<entry>: {<field>: {data, kind}, null for gone}}}` (AUTH-03) |

<a id="a-runs-plan"></a>
## A run's plan

USR-02, USR-03:

```mermaid
sequenceDiagram
  participant D as driver
  participant S as sandbox service
  participant X as job plan, in the stack's executor
  participant C as credentials service
  participant R as the run's containers
  D->>S: start: args, env, directory? (run.sh), effort?
  S->>X: the same, and the run's record
  X->>S: entered: the settings
  X->>C: the authentications the configuration names
  alt there can be no plan
    X-->>S: why
    S-->>D: refused, no session
  else
    X-->>S: plan, command, what the session is known by, model and effort
    S->>R: started, each with its part of the plan
  end
```

| Field of `plan` | Holds |
|---|---|
| `run` | what the run's process needs of the configuration: `id` (the run's on the services), `env` (its environment, with `SANDBOX_HOST_NAME`, USR-10), `agent`, `plugins`, `resume`, `chat`, `record` (a new run's, SET-82), `starter` (the starter's environment, ORC-61), `known` (the projects and project groups there are, INST-136), `said` (what the run's user is told of how it was worked out) and `began` (for LOG-26). The driver interface's own, which the service does not interpret |
| `files` | `[{path, data}]`: each file of the plan by its path in the plan's directory, its content in base64: `settings/auth.json` with the entries the run names alone, `settings/auth-files/<entry>/<field>`, `further/<entry>/token` for the [token signed for an entry](#federated-google-credentials), `certificates/<path>` for the certificates added to the host, where an enabled plugin's manifest has `hostCertificates`. A credential names its token by the place in the plan's directory, `/tmp/plan` in every executor's container |
| `paths` | `{VAR: path}`: each variable that is to name a path in the plan's directory: `SANDBOX_SETTINGS_DIR`: `settings`, `SANDBOX_HOST_CERTIFICATES`: `certificates`, and the variables an entry's files fill |
| `user` | `{entries}`: the names of the authentications the run's configuration names (CPX-09) |
| `follow` | `[{entry, path, version}]`: each signed token by its place in the plan, with the version of its entry as it was read, for the sandbox service to have watched (USR-13) |

| | |
|---|---|
| Named by the configuration | each setting of type `auth` with a value, wherever it is declared, `--set` among them |
| Settings variables in `env` | count for nothing (SET-31) |
| A resume | goes by the model and effort last picked (SET-75) |
| A demo's lock | the plan's project and branch; of a resumed group's run its record's |

<a id="what-a-runs-containers-are-handed"></a>
### What a run's containers are handed

| Container, named by the session (SBX-32) | Mounted read-only at `/run/claude-sandbox` | Holds |
|---|---|---|
| the run's, `claude-sandbox-run-<session>` | the secret `sandbox/<session>-run` | `driver` and `holder`, the two tokens; `plan`: the plan's `run`, `paths` and `user` as JSON |
| its executor's, `claude-sandbox-executor-<session>` | the secret `sandbox/<session>-executor` | `token`; `plan`: `{paths, files: [{path, key}]}`; and each file of the plan as a value of its own, `key` (SEC-117) |

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  sec["the secret: flat values"] --> dir["/tmp/plan, 0700:<br/>a link for each file,<br/>made as the executor starts"]
  dir --> env["the variables of paths,<br/>in the jobs' environment"]
```

| | |
|---|---|
| A file of the plan | one value; all together 640 KiB at most (USR-06) |
| A container's own log | the last 1 MiB is kept with the session (SBX-60) |

<a id="federated-google-credentials"></a>
### A Google credential on the sandbox's own identity

USR-12 to USR-14, AUTH-43. For an entry without an uploaded `credentialFile`:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  cred["credentials service:<br/>signs a token for the entry"] --> ext["google_account.py: a credential<br/>that names provider and token"]
  ext --> g["Google: the service<br/>account's token"]
```

| Who | Has it |
|---|---|
| a run's jobs (a mint, a plugin's own process) | in the plan, the token beside the credential. The sandbox service has the entries of `follow` watched (`watch`, with `seen`), and once told `changed` asks for the new token (`get` with `token`) and puts it anew (`secret.put`). Nothing else in a plan is ever put anew. An entry that has a credential file of its own by then, or for which nothing is signed any more, keeps the token it has, and the log says so |
| the credential proxy | in `google`, with each `get`. It writes credential and token to a directory of its own under `/tmp` for the length of one mint, since Google's library takes paths alone |
| a job without a run | in the settings directory that it makes for its plugin's code |

<a id="a-run-without-a-session"></a>
### A run without a session

For the tests alone (USR-06):

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  cmd["runs.command(),<br/>itself the driver"] -- "hand_plan" --> svc["sandbox service:<br/>an id, kept 60 s"]
  svc -- "the id" --> open["open_run, as session"]
```

## Settings

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  system["system: settings.json"] --> group["group: groups/&lt;name&gt;.json"]
  group --> project["project: projects/&lt;name&gt;.json"]
  role["role: roles.json,<br/>groupSettings.&lt;group&gt;"] --> resolved["resolved settings of a run (scopes.py)"]
  project --> resolved
  resolved -- "names entries of" --> auth["auth.json"]
```

| | Kept by |
|---|---|
| system, groups, projects, roles | sandbox service |
| authentications | credentials service |

| The core's own (`kernel.json`), among them | Variable |
|---|---|
| a project's `repo` (CFG-04) | `REPO_URL` |
| a group's `branchPrefix` (SET-23) | `BRANCH_PREFIX` |
| a role's `orchestrates`, for each project group | `ORCHESTRATES=1` |

<a id="declaring-settings"></a>
### Declaring settings

| | |
|---|---|
| Declared in | its owner's `plugin.json`, `agent.json` or `kernel.json`, with a `scope` and a `section` |
| A variable | read by one owner alone |
| `keysFrom: [file, key]` | on a setting, a list's `items` or an object's `fields`: the keys of an object in a JSON file of the plugin's |

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  m["manifest: keysFrom"] --> c["catalog.py"]
  c -- "read, inside the<br/>plugin's folder" --> k["keys, all a driver sees"]
  c -- "not readable" --> x["plugin left out,<br/>error logged"]
```

## The driver interface

| Path in `drivers/<name>/` | Runs as | When |
|---|---|---|
| `driver.json` | — | read by the installers and root's program |
| `setup.sh` | you | `install.sh`'s hook, for what a manifest cannot declare |
| `main.py` | you | the program: on the host, or in its containers |

| Key of `driver.json` | |
|---|---|
| `launchers` | commands that install.sh puts on the PATH |
| `flags` | of install.sh, each with the stack's option it becomes and the flags it excludes |
| `containers`, `networks` | the driver's containers of the stack, and networks of its own (CMP-14, STK-30) |
| `published` | in one manifest alone: the container with the published port, its network, the sign-in before it (STK-10) |
| `pages` | it hands out the pages (CMP-22) |
| `ordinaryWord` | its name is a word of the language too (CMP-09) |

## A run's record and its end

| The record keeps | |
|---|---|
| the run's own branch | worked out once (SET-78); a plugin reads `RUN_BRANCH` |
| the branch it works on, project, role, parent | SET-82, SET-83 |
| its target branch, or that it is the default one | SET-88 |

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  START(( ))
  Recorded(["<b>Recorded</b>"])
  Forgotten(["<b>Forgotten</b>"])
  MarkedDeleted(["<b>Marked deleted</b>"])
  END_(("gone"))
  START -- "the run is created" --> Recorded
  Recorded -- "its last session<br/>deleted, nothing keeps<br/>it (SVC-53)" --> Forgotten
  Recorded -- "its last session<br/>deleted, but an open<br/>item on its branch, a<br/>view that cannot be<br/>trusted, or a kept child<br/>(SVC-54 to SVC-56)" --> MarkedDeleted
  MarkedDeleted -- "resumed" --> Recorded
  MarkedDeleted -- "the sweep, once none of<br/>these is left (SVC-57 to<br/>SVC-65)" --> Forgotten
  Forgotten --> END_
```
