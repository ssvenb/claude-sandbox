# Architecture of `src/interfaces/driver`

How `src/interfaces/driver` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## Layers

<a id="jobs-and-their-executors"></a>
### Jobs and their executors

A **job executor** is one program of the driver interface (layer 5), on layer 4's service client. It connects to the services
as a client and takes their jobs, as a driver takes the delegation service's requests: no service
calls it, nothing has to find it, and it listens nowhere. A run's executor is a container of its own (SBX-32); the stack's is the container `jobs` of the stack (JOB-03), for
what runs without a run. Neither opens a file of the user's (USR-01).

The program is `src/interfaces/driver/host/executor.py`, without arguments. With a token of `executor@<run>` in
`SANDBOX_SERVICE_TOKEN` it is that run's executor, started by the sandbox service; with none it is the stack's, which reads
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

Two ops of each service that has jobs, the two kinds of executor's alone (`executor`, `stack-executor`: SEC-147):

| Op | Takes → answers |
|---|---|
| `jobs` | `running?`: the ids of the jobs it kept while the service was away (JOB-08), left out where there are none → a stream, whose events are `{"start": {id, kind, args, input?, env?, tokens, timeout?}}`, `{"say": {id, line}}` and `{"end": <id>}`; `refused` where they name a run's job the service has given up (JOB-14); `conflict` where one of its identity is connected (JOB-10) |
| `job` | `id`, and any of `out`, `err` (a part of what it printed, in base64), `exit` (its status, an integer; -N: killed by signal N) or `error` (`{kind, message}`: killed at its timeout, `timeout`; past 64 MiB, `too_large`; not started, `bad_request`), and `last` (`true`: the job is over) → nothing |

An executor takes from a service the kinds that the table below gives that service for that executor, and answers any other `bad_request` (JOB-09): of the stack's executor the sandbox service has `plan`, `settings` and `watch` alone.

`args` is a list of texts and `input` a text, the job's standard input; `tokens` is `{identity: token}`; `env` is there for a
run's job alone; `timeout` is in seconds, left out for what lasts. An executor starts `views.py job KIND ARGS…`. The `job`
requests go in their order over a second connection.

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

The jobs in which plugin or agent code finds a settings directory (`catalog`, `action`, `worker`, `status`, `view-provide`, `suggest`, `agent-models`), and `page-command`, have an empty directory of their own below `/tmp`, which goes with them.

A worker prints `{"ready": true}` once its plugin is loaded, then one line for each line it is sent (`say`). What only the
service knows of a page server's job (the port it is to listen on and its secret, SEC-114) it hands as JSON in the job's `input`; the
server says where it listens with a line `{"host", "port"}`, since one may listen in a container of its own.

<a id="the-worker-watch"></a>
**The worker `watch`.** What one service has to know of what the others keep, since no service asks another (rule 8). One for each service that has asked for one, started at its first need and again as an executor
connects. It asks the services as the stack's executor (`changes`, `authentication`), and the agent service with the agent's own token (`login_changes`). A **name** is `system`, `roles`, `group:<name>` or `project:<name>` (the sandbox service's), `auth:<entry>` (the credentials
service's) or `login:<agent>` (the agent service's). Each line either way is one JSON object:

| The service says | The worker prints |
|---|---|
| | `{"ready": true}`, first |
| `{"watch": [name, …], "seen"?: {name: version}, "as"?: {name: token}}`: watches these too, on top of those it watches already; `as`: the token by which a name's service is asked, an agent's for its login | `{"changed": name, "version": version}` each time one is another. With `seen`, also at once for each name of `watch` whose version is not the one given, or that `seen` lacks; without it, for later changes alone |
| `{"look": name}` | `{"look": name, "version": version}`: as it is now, or `error` |
| `{"get": entry}` | `{"get": entry, "entry": {…}, "files": {field: base64}, "version", "google"?: {provider, token}}`: the authentication as it is now, to mint with; what each of its files holds, by the field's name without `File` (AUTH-03); `google`, for one [on the sandbox's own identity](#federated-google-credentials). Else `{"get": entry, "error": why}` |
| `{"get": entry, "token": true}` | `{"get": entry, "token": base64, "version"}`: the token signed for it alone (USR-13); `error` where it has a credential file of its own by now, or nothing is signed for it |

- **A version** is a JSON value that the service that keeps the thing makes, and that is another once the thing was saved again, also with the same content (USR-05), or another token was signed for the entry (AUTH-39). `null` where there is none, which is how a service learns that one is gone. Whoever is handed one compares it and
  reads nothing from it.
- **No change goes untold between a read and its watch** (USR-09). A service that answers what it keeps takes the version *before* it reads the content. Whatever job reads for a service passes the versions on: `catalog` in its `files`, by the names above, also where it fails (`{"error": why, "files": {…}}`), a provider in its `files`. The service hands these on as
  `seen` when it has the names watched, and drops what it derived once told `changed`. What is watched already is not watched anew: whatever changed since is told as ever.
- **How it hears of one**: a stream of the service that keeps it, one for each service and token, which begins with the version of each name. Where that service goes, the stream is opened again every 0.5 s, and a version that is another by then is told, so nothing that changed meanwhile goes untold.
- **A job under way when a change is told** may have read the earlier content: its answer is not reused, and it is run again (USR-05).
- **The executor away.** The service cannot know of a change then. It goes on with what it has, and watches again with `seen` as soon as
  one connects, which tells it of what changed meanwhile.
- Questions are answered one after the other; nothing of what a `get` gives is written to a log.

<a id="the-settings-worker"></a>
**The worker `settings`** (USR-19, SEC-126). What a driver shows and saves of what the user has entered. The sandbox and the credentials service have an op `settings` each, the driver's alone, and one worker each, to which they pass on what was asked together with all that they keep; the worker answers what the driver is told and what is to be kept from then on, and keeps nothing itself.
Checks of a value against its declaration, the layering of the settings and the masking are the driver interface's, in the job (`settings_job.py`, with `checks.py`, `config.py`, `scopes.py`, `auth.py`). Each line either way is one JSON object:

| The service says, with `id`, `of` (`settings` or `authentications`: which of the two asks) and `held` (what it keeps) | The worker prints, with the `id` |
|---|---|
| `{"read": what}`: `system`, `group:<name>`, `project:<name>`, `roles` | `{"ok": its content}`; `not_found` where there is none |
| the same of `projects`, `groups` | of `projects` `{<project>: <the group it names, "" for none>}`, of `groups` `{<group>: <the agent its runs take>}`, in their order |
| the same of `auth` | `{"config", "files"}`: the entries, with `(saved, not shown)` for each field but those that the entry's own type declares as no secret; `{<entry>: {<field>: {kind, size, modified}}}` for each file in place |
| `{"save": what, "value"}`: a name as `read` has it, `auth`, or `role:<name>`, that role alone put among the roles | `{"ok": true, "keep": …}`, or `{"error": {kind, message}}`; `too_large` where it would hold more than 640 KiB of its own |
| `{"remove": what}`: `group:<name>`, `project:<name>`, `role:<name>`, or `file:<entry>/<field>`, an authentication's file | the same; `not_found` where there is none |
| `{"file": [entry, field], "data": base64}` | the same, for an authentication's file (AUTH-20, AUTH-43, AUTH-47) |

- **`keep`** is, for the sandbox service, `{<name>: what it is to hold, null for gone}`; for the credentials service `{entries, renamed?}`, `renamed` saying which entry has only another name now, so that its files follow it (AUTH-03), or `{files: {<entry>: {<field>: {data, kind}, null for gone}}}`.
- **Whole, by what there was.** The service keeps it once the answer is there. If another save came in between, the answer was worked out from what is no more, so it is asked again. An import (CFG-30) is saved by the same ops, thing by thing, once all of it was checked with the same code.
- **What a job is given.** A run's job gets the run's environment with the `start`, and finds the files of [the run's plan](#a-runs-plan) (USR-03) in its
  container; a job without a run has the executor's own environment, from the environment file, so no setting or secret of another crosses the wire (SVC-44). `SANDBOX_SETTINGS_DIR` names in both a directory whose `auth.json` has the entries that the configuration names and no others, each with its files (AUTH-24): the plan's, or one that the
  job makes in the directory of its own. What a job without a run reads of the configuration (a group's settings for `agent-models`, a kind's authentication for `suggest`) it asks of the two services as the stack's executor (`entered`, `authentication`; `entered.py`) and works out itself: the service and the driver that asked pass names and values alone.
- **Ended with everything it started** (SVC-42). Each job has a supervisor process of its own that is a child subreaper: a
  process that leaves its parent, its group and its session is handed to that supervisor by the kernel, which therefore finds
  and kills it. This needs no systemd scope and no idle moment, which lab/034's sweep did. To find what is left, a
  supervisor reads `/proc` for its own descendants, once its job (or the one call it holds to a timeout) has ended or is to be
  killed (POLL-36). Two modules hold supervisors, and `tests/unit/test_architecture.py` lets these alone do so (SVC-82):
  `src/interfaces/driver/host/executor.py` (one for each job) and `src/interfaces/plugin/host/api.py` (`in_process`, one for
  a call within a job).
- **The run's job and time.** Only the executor counts the 60 s of the exit hooks (SBX-05), which run in the job's own process alone (PLG-20). A job that ended leaves
  its processes 5 s after a SIGTERM (JOB-11). One that a hook forked has the job's own handler, and ends at once on a SIGTERM, SIGHUP or SIGINT, with 128 plus the signal; one forked while the exit hooks run holds signals back as the job does then, and is killed after the 5 s. A plugin's own process (SBX-38), none of the job's, has 30 s to end what it began.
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
  SIGTERM, and 5 s (JOB-11). A run's process that still runs is told by its own hold (SVC-78). The stack's executor has no run,
  and is never refused for good.
- **What a run's executor cannot do.** Its container holds the tokens of its run's plugins and agent and the files of its plan:
  not the driver's token, not the service key, nothing else of what the user has entered (SVC-33, SEC-116, SEC-147).

**What the stack's executor has** (JOB-03, SEC-124, SEC-129). Besides what each container from the sandbox's own images is handed of itself (STK-40, STK-16) three things are mounted, each to read alone: its token, the environment file and the certificates that were added to the host by hand (STK-37), at `/run/stack/`. Nothing of the user's home is, nor of the stack's volume. What the user has entered it asks for, and it alone is answered with
it as it is kept (SEC-147), since it works out the plans and mints for what runs without a run. [What that is worth to whoever took it over](../../../../spec/ARCHITECTURE.md#what-a-drivers-container-can-reach).

### The sandbox service

<a id="a-runs-plan"></a>
**A run's plan** (USR-02, USR-03). A driver hands `start` the run's arguments, as run.sh takes them (`args`), and the environment the run is started with (`env`), and nothing it has read. run.sh alone hands over the directory it was started in too (`directory`), which picks no project (CFG-20). The sandbox service has the stack's executor work the plan out with the driver interface's code (the job `plan`),
whose input has these three, the reasoning effort the starter asks for (`effort`, no argument of run.sh's) and the run's `record`, since a job without a token can ask no service for that, and starts the session with what comes back: the plan, the command of the run's process, what the session is known by (its key, its demo's locks, its meta), and the model and effort its agent is told. Where there can be none, `start` answers `refused` with the message, and there is no session.
The job asks the sandbox and the credentials service for what the user has entered by its own environment, never by `env` (USR-02). From then on nothing of that is asked for the start: what is saved afterwards makes no other run.

| Field of `plan` | Holds |
|---|---|
| `run` | what the run's process needs of the configuration: `id` (the run's on the services), `env` (its environment, with `SANDBOX_HOST_NAME`, USR-10), `agent`, `plugins`, `resume`, `chat`, `record` (a new run's, SET-82), `starter` (the starter's environment, ORC-61), `known` (the projects and project groups there are, INST-136), `said` (what the run's user is told of how it was worked out) and `began` (for LOG-26). The driver interface's own, which the service does not interpret |
| `files` | `[{path, data}]`: each file of the plan by its path in the plan's directory, its content in base64: `settings/auth.json` with the entries the run names alone, `settings/auth-files/<entry>/<field>`, `further/<entry>/token` for the [token signed for an entry](#federated-google-credentials), `certificates/<path>` for the certificates added to the host, where an enabled plugin's manifest has `hostCertificates`. A credential names its token by the place in the plan's directory, `/tmp/plan` in every executor's container |
| `paths` | `{VAR: path}`: each variable that is to name a path in the plan's directory: `SANDBOX_SETTINGS_DIR`: `settings`, `SANDBOX_HOST_CERTIFICATES`: `certificates`, and the variables an entry's files fill |
| `user` | `{entries}`: the names of the authentications the run's configuration names (CPX-09) |
| `follow` | `[{entry, path, version}]`: each signed token by its place in the plan, with the version of its entry as it was read, for the sandbox service to have watched (USR-13) |

- **What counts as named**: every setting of type `auth` with a value in the run's configuration, wherever it is declared: one of its own, a field of
  an object, an entry of a list (a route's, a VPN service's, a `tokens` entry's), the agent's profile's, one given by `--set`.
- <a id="federated-google-credentials"></a>**A Google credential on the sandbox's own identity** (USR-12 to USR-14; [how it works](../../../../spec/ARCHITECTURE.md#google)). For an entry without an uploaded `credentialFile` the credentials service signs a token, and `common/host/google_account.py` writes the credential that names the provider and the token's place (`external_account`). An uploaded credential needs nothing of the host (AUTH-43), so it has no
  further file. Nobody looks for a credential elsewhere: not in gcloud's directory, not by a variable, not at the metadata address (USR-14). Everyone who needs a Google token has it so:

  | Who | Has it |
  |---|---|
  | a run's jobs (a mint, a plugin's own process) | in the plan, the token beside the credential. The sandbox service has the entries of `follow` watched (`watch`, with `seen`), and once told `changed` asks for the new token (`get` with `token`) and puts it anew (`secret.put`). Nothing else in a plan is ever put anew. An entry that has a credential file of its own by then, or for which nothing is signed any more, keeps the token it has, and the log says so |
  | the credential proxy | in `google`, with each `get`. It writes credential and token to a directory of its own under `/tmp` for the length of one mint, since Google's library takes paths alone |
  | a job without a run | in the settings directory that it makes for its plugin's code |

- <a id="what-a-runs-containers-are-handed"></a>**Where the files lie, and how the run's process gets the rest.** The service takes the plan apart as the session starts, and keeps none of it itself:

  | Container, named by the session (SBX-32) | Mounted read-only at `/run/claude-sandbox` | Holds |
  |---|---|---|
  | the run's, `claude-sandbox-run-<session>` | the secret `sandbox/<session>-run` | `driver` and `holder`, the two tokens; `plan`: the plan's `run`, `paths` and `user` as JSON |
  | its executor's, `claude-sandbox-executor-<session>` | the secret `sandbox/<session>-executor` | `token`; `plan`: `{paths, files: [{path, key}]}`; and each file of the plan as a value of its own, `key` (SEC-117) |

  A secret is flat, a plan is not. So the executor, as it starts, makes the plan's directory at `/tmp/plan` (0700), each file in it a link to its value, so that a value put anew
  (USR-13) is what the next reader finds. The variables of `paths` name places there, in the environment of the run's jobs, which the run's process sets before it opens the run anywhere. A
  file is one value, at most 640 KiB, as all of them together are (USR-06). `open_run` takes no `plan`: it names the session. The containers and secrets of a resumed run are another session's.
  What the run's own containers write themselves (a holder's or an executor's diagnostics) goes to Docker's own log of that container and not to the journal (STK-11): the broker gives a container of the kinds `run`, `executor` and `plugin` Docker's `local` driver with two files of 10 MiB, from which `workload.log` reads the
  last 20 lines SBX-35 wants. The log goes with its container, so the sandbox service keeps the last 1 MiB of it with the session before it removes that (SBX-60). What a run's process prints is none of it: that goes over the holder's connection.
  The environment that `start` is given is only what the plan is worked out from: the run's own is the plan's, less what the image sets (USR-16).
- **What a starter's environment does not say**: where the settings are. `SANDBOX_SETTINGS_DIR` and `PROJECT_CONFIG_FILE` in it count for nothing (SET-31).
- **What a resume goes by**, whichever driver asks for it, `run.sh --chat --resume` among them: the model and effort last picked, as the record has them (SET-75).
- **The demo's lock** is that of the project and the branch the plan has, whatever the start named: for a project group's run on a project, and for a resume that names no project, run.sh's too; of a resumed group's run they are its record's.
- <a id="a-run-without-a-session"></a>**A run without a session.** `runs.command()` is also a process of its own, itself the driver: it works the plan out, does the run and exits with the run's exit status, 1 where the plan is refused (USR-06).
  No driver of the sandbox starts one so; its tests do. Such a run has no session, so its process hands its plan with the driver's op `hand_plan`, which puts the files in the secret of an executor's container and answers an id for `open_run` to name as `session`; it is let go
  of where no run is opened with it within 60 s. For the tests' sake too, `open_run` without a `session` gives the run such an id itself, and `start` takes a session that is no run by its `argv`, in place of `args`.
- **`run.sh --chat`** starts such a session as every driver does, prints its id as soon as the service has answered the `start`, on a line of its own, and stays until the session has ended. Then it prints
  the session's `boot` events, what the run printed that was no event of its chat, since with the id alone a run that failed would not say why.

## The plugin interface

### Settings

```
 what the services keep of what the user has entered; a message names each by its name in an export
 system   settings.json                      the sandbox service
   └─ group    groups/<name>.json
        └─ project  projects/<name>.json
 role     roles.json  →  groupSettings.<group>
 auth     auth.json   (the authentications the settings name)      the credentials service
          ───────────────────────────────────────────────────────────
          laid side by side (scopes.py); a key that belongs to another layer is refused
```

The core's own settings (`kernel.json`) include, besides the agent, its profile, the target branch, the
model and the reasoning effort: the project's `repo` (`REPO_URL`, CFG-04), the group's `branchPrefix`
(`BRANCH_PREFIX`, SET-23) and a role's `orchestrates` per project group (`ORCHESTRATES=1`). No
plugin owns them: one that clones reads `REPO_URL` and `BRANCH_PREFIX`, one that orchestrates reads
`ORCHESTRATES`, and the driver interface and the web UI decide from `orchestrates` alone which runs are a
group's orchestrators. Such plugins are switched on by their own `enabled`.

<a id="declaring-settings"></a>
Every setting is declared by its owner (`plugin.json`, `agent.json`, `kernel.json`) with a `scope` and a `section`, and no two owners read the same variable.

A plugin's setting may take the keys it allows from a file of the plugin's: `keysFrom: [file, key]` names a JSON file in the plugin's folder and an object in it (the permissions that a forge knows, say), and may sit on a setting, on a list's `items` or on an object's `fields`. The driver interface's catalog (`src/interfaces/driver/host/catalog.py`) resolves it into `keys`, that object's keys, so that drivers still read no manifest and see only `keys`. It resolves `file` inside the plugin's folder: a path that leaves the folder counts as unreadable. A plugin whose `keysFrom` file or key cannot be read is left out of the catalog, with a logged error naming the plugin and the file, as a plugin with any other broken manifest is.

## The driver interface

| Path in `drivers/<name>/` | Runs as | When |
|---|---|---|
| `driver.json` | — | read by the installers and root's program: `launchers`; `flags`, each with the option of [the stack's](../../../../spec/ARCHITECTURE.md#the-stacks-options) it becomes and the flags it excludes; `containers`, the driver's containers of the stack, and `networks`, those of its own that they are on (CMP-14); `published`, in one driver's manifest alone: which of its containers has its port published, at which network, and which one stands in front of it with a sign-in (STK-10). Read by what works out what is built on what, and by the check of names: `pages`, that the driver hands out the pages (CMP-22), and `ordinaryWord`, that its name is a word of the language too (CMP-09) |
| `setup.sh` | you | `install.sh`'s install hook, for what a manifest cannot declare; no driver has one any more |
| `main.py` | you | the program: the cli's on the host, the others' in their containers, whose command and networks their manifest has (`containers`, CMP-14) and whose mounts root's program adds (STK-30) |

## Feature mechanics

| Feature | Where |
|---|---|
| The run's branch | worked out once by the driver interface (`runs.py`) and kept with the run (SET-78); the plugin that clones reads `RUN_BRANCH`, a driver the kept name |
| A pull request's run | the run's record keeps the branch it works on, its project, role and parent (SET-82, SET-83), and its target branch as resolved at creation, `{branch}` expanded, or that it is the default branch (SET-88); the web UI looks a pull request's head branch up among the records: **Resume** the top orchestrator run, else **Continue on this branch** |
| Deferred forget | deleting a run's last session forgets it, or keeps it marked deleted while an open item is listed on its branch or a child of it is kept (SVC-53..SVC-56); the sweep's container alone forgets a kept run later (SVC-57..SVC-65), since no service daemon calls another (rule 8) |
