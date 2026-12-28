# Architecture of `src/interfaces/driver`

How `src/interfaces/driver` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## Layers

<a id="jobs-and-their-executors"></a>
### Jobs and their executors

A **job executor** is one program of the driver interface (layer 5), on layer 4's service client. It connects to the services
as a client and takes their jobs, as a driver takes the delegation service's requests: no service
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
| `page-command PLUGIN NAME [ARG]` (SBX-22), in an empty directory of its own under `/tmp`, which goes with it | sandbox | the run's | `plugin:<name>@<run>` | 20 s |
| `page-server PLUGIN` (SBX-23) | sandbox | the run's | `plugin:<name>@<run>` | the run, kept when the service goes |
| `mint plugin\|agent OWNER CREDENTIAL` (CRED-06) | credentials | the run's | `plugin:<name>@<run>`, `agent:<name>@<run>` | its timeout |
| `provide PLUGIN TYPE WHICH`, `gives PLUGIN TYPE` (CRED-11) | credentials | the run's | `plugin:<name>@<run>` | 30 s |
| `view-provide PROJECT PLUGIN TYPE WHICH`, and the `catalog` it needs | credentials | the user's | `plugin:<name>` | 30 s |
| `credential-provider PATH OPTIONS` (CPX-03), `OPTIONS` as JSON; its input the [authentication its options name](../../../services/credproxy/spec/ARCHITECTURE.md#a-providers-authentication), if any | credproxy | the run's | whoever served the route | 30 s |
| `paths`, `catalog PROJECT` (POLL-46, POLL-10) | poll | the user's | nobody: no token | 30 s |
| `action PROJECT PLUGIN NAME ARG` (POLL-10) | poll | the user's | `plugin:<name>` | 30 s |
| `status PROJECT PLUGIN`, the change as JSON its input (POLL-44) | poll | the user's | `plugin:<name>` | 60 s |
| `suggest PLUGIN GROUP`, the setting's value its input (POLL-45) | poll | the user's | `plugin:<name>` | 60 s |
| `worker PROJECT PLUGIN SOURCE`: a source's job worker (POLL-10) | poll | the user's | `plugin:<name>` | while a want names the source |
| `agents`, without arguments: the names of the agents there are, before each agent's `agent-forget` (AGS-12) | agent | the user's | nobody: no token | 60 s |
| `agent-signed-in AGENT`: whether there is a login file, and [in a container](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) whether the agent's program takes it (AGS-16, AGS-17) | agent | the user's | `agent:<name>` | 60 s |
| `agent-suggest AGENT`, `agent-models AGENT GROUP`, `agent-forget AGENT RUN_ID` (AGS-11, AGS-12) | agent | the user's | `agent:<name>` | 60 s |
| `user-files`, without arguments: a worker of core code that [watches files and gives entries](#the-user-files-worker) (USR-05, USR-09) | poll, credentials, credproxy, sandbox (USR-13) | the user's | nobody: no token, no environment | as long as the service |
| `user-tree PATH NAME…`: the path, then the names to leave out: a directory (or a file, or a link) as `cp -a` sees it, less the names (those in the path itself, not deeper), as a tar on its output, up to 4 GiB, passed on as it comes (AGS-03); a link is given as a link, `PATH/.` is the directory it leads to; exit status 4, the path on its standard error, where nothing is there | agent | the user's | nobody: no token, no environment | 600 s |
| `user-login PATH`: takes the exclusive lock (`flock`) on the file's directory, waiting for it, then prints the file; it replaces the file as it is told and [keeps the lock as long as it lives](../../../services/credproxy/spec/ARCHITECTURE.md#the-lock-of-a-refreshed-login) (AGS-08, AGS-13) | agent | the user's | nobody: no token, no environment | 60 s |
| `agent-sign-in AGENT`: has [the sign-in's container](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) started, prints what an image's build says and then the link, takes the code as a `say`, writes the login, then runs the after-sign-in hooks (AGS-11, AGS-16) | agent | the user's | `agent:<name>` | until its code came, or another sign-in |

A worker prints `{"ready": true}` once its plugin is loaded, then one line for each line it is sent (`say`). What only the
service knows of a page server's job (the port it is to listen on and its secret, SEC-114) it hands as JSON in the job's `input`; the
server says where it listens with a line `{"host", "port"}`, since one may listen in a container of its own.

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
the files and the masking are the driver interface's, in the job (`config.py`, `scopes.py`, `auth.py`).

| The service says | The worker prints |
|---|---|
| `{"id", "read": what}`: `system`, `group:<name>`, `project:<name>`, `roles` | `{"id", "ok": the file's content}`; `not_found` where there is none |
| the same of `projects`, `groups` | of `projects` `{<project>: <the group its file names, "" for none>}`, of `groups` `{<group>: <the agent its runs take>}`, in their order |
| the same of `auth` | `{"exists", "config", "files"}`: whether there is an authentication file; its entries, with `(saved, not shown)` for each field but those that the entry's own type declares as no secret; `files`: `{<entry>: {<field>: {kind, size, modified}}}` for each file in place |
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
  SIGTERM, and 5 s (JOB-11). A run's process that still runs is told by its own hold (SVC-78). The user's executor has no run,
  and is never refused for good.
- **What a run's executor cannot do.** Its container holds the tokens of its run's plugins and agent and the files of its plan:
  not the driver's token, not the service key, no other file of the user's (SVC-33, SEC-116).

<a id="what-the-users-executor-has-mounted"></a>
**What the user's executor has mounted** (USR-20..USR-22, USR-26, SEC-109, SEC-122). install.sh works the list out with the driver interface's own functions, as the user, each time it runs, prints it and hands it to root's program as the option `mounts`:

| What | Which | |
|---|---|---|
| the settings directory | `SANDBOX_SETTINGS_DIR`, else `~/.config/claude-sandbox`: `settings.json`, `roles.json`, `groups/`, `projects/`, `auth.json`, `auth-files/` | written; made where missing |
| the agents' `userFiles` with `writes` | the agent's config directory, as its setting names it, else the entry's `default` | written (the login alone, AGS-15); made where missing, for a sign-in |
| the agents' other `userFiles` | the same of an agent that writes nothing there; a file that lies in the home, alone | read |
| `hostFiles` of the core and the plugins | the directory of Google's application default credentials (`CLOUDSDK_CONFIG`, else `~/.config/gcloud`; `GOOGLE_APPLICATION_CREDENTIALS`, by `--env`); a plugin's directory, as its setting names it, else its `default` | read |
| what a federated Google credential names | the directory of each further file (USR-12) of the credentials in `auth-files/` and of the application default credentials | read |
| `--mount DIR` | whatever no setting names: a project's file of `PROJECT_CONFIG_FILE`, what a link in one of the above leads to | read |

- **A setting that names a path** counts as every project, group, role and this machine's settings have it. So a user who changes one runs `./install.sh`, and nothing more; until then a run that needs the path is refused, and says so (USR-21). A setting of its own for this
  would be a second place to say the same.
- **Always the directory, never the file.** Programs replace a file by a rename, and a container that has a single file mounted keeps the one that was there. A lock on the directory (AGS-13) and a renewed file in it hold on both sides, since it is the same directory.
- **The one exception: a file that lies directly in the home** (USR-22), an agent's own file of the user's MCP servers, say. Its directory is the home, which is never mounted. So it is mounted alone, as it was when the container was last started from new, and a server added on the host after that is known
  with the next `./install.sh` or restart of the stack. The user chose this over the whole home and over a copy at each run, as [stage 6](../../../../spec/ARCHITECTURE.md#what-stage-5-leaves-to-stage-6) drops the user's Claude settings altogether.
- **What is refused is known by where it really is** (SEC-122): the home, the directories above it and the sandbox's state (`~/.local/state/claude-sandbox`, the place at which the containers have theirs with the keys) as they are spelled and with every link resolved, so that a home that is a link is no way round it; and the directories of the broker's sockets, `/run/claude-sandbox` and `/run/claude-sandbox-host`. A home that is a bind mount of another path is not recognised by that other path.
- **A mount that is gone at a start** (USR-26): one to read alone is left out, with a warning in the journal, and is back with the next start at which it is there; the options stay as they are. A link in its place, another owner or a missing directory that is to be written to stops the stack.
- **Each at its path as it is written**, its source with every link on the way resolved by install.sh. So an agent's config directory may be a link into a dotfiles repository; a link *in* a directory that leads out of all of these leads nowhere in the container.
- **A path that is not there** is not mounted either. The container cannot tell it from one that is there and not mounted, so there is one message for both.
- **A sign-in** needs the login file's directory alone: the job writes what [the sign-in's container](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) left into the file, under its lock (USR-23). The agent's program never runs beside the user's own directories.

### The sandbox service

<a id="a-runs-plan"></a>
**A run's plan** (USR-02, USR-03). A driver hands `start` the run's arguments, as run.sh takes them (`args`), and the environment the run is started with (`env`), and nothing it has read. A run without a project is known by the directory it is started in, which run.sh alone hands over (`directory`). The sandbox service has the user's executor work the plan out with the driver interface's code (the job `plan`),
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
  and the `authType` `gcp-service-account`, whose default is `application_default_credentials.json` in gcloud's directory: the one `CLOUDSDK_CONFIG` names, else `~/.config/gcloud`. No manifest declares them: several
  plugins need them, for a mint, a process of their own or a route, each through an entry of that type, so the entry decides. A run gets them where it names
  such an entry without a `credentialFile` in place, and its code finds them by the variable, as Google's library does; the credential proxy gets them with
  the entry (`get`), and where there are none asks the host's metadata server alone, never Google's library to look for a file (USR-01); a job without a run (a view's token) finds the user's own, being the user's executor's. The variable stays
  unset where the user set none and the file is not there, so that a host whose identity is its metadata server works as before, from a container with a way out too.
- <a id="federated-google-credentials"></a>**Federated Google credentials** (USR-12..USR-14; part 4.3a). Such a credential holds no secret but says where one is, in files that are renewed while a run goes on (an hour's token, a certificate). One function of the
  driver interface finds them (`credential_source.file`; the certificate configuration, by default `certificate_config.json` in gcloud's directory, with its `cert_path` and `key_path`; `trust_chain_path`)
  and writes the credential with other paths in their place. One that impersonates a service account says so in its `service_account_impersonation_url` and names its files in the same places. One of the type
  `impersonated_service_account` with a federated credential as its `source_credentials` is no case of these: Google's library refuses it, on the host as in a run, so no file is looked for in there. Everyone who needs a Google token has them by it:

  | Who | Has them |
  |---|---|
  | a run's jobs (a mint, a plugin's own process) | in the plan, beside the credential, whose paths name them there. The sandbox service has the files of `follow` watched (`user-files`, with `seen`), and once told `changed` asks `get` with `plan` and puts each value anew (`secret.put`). Nothing else in a plan is ever put anew: where `get` answers another credential than the run has, the service puts nothing and logs it. It cannot read what it put, so it keeps with the run a digest of each file of the plan that is not under `further/` |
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
  last 20 lines SBX-35 wants. Where Docker has no journal beside it (a test's, in a container: no `/run/systemd/journal/socket`) the broker takes `local`, for the tests alone: the stack needs systemd. What a run's process prints is none of it: that goes over the holder's connection.
  The environment that `start` is given is only what the plan is worked out from: the run's own is the plan's, less what the image sets (USR-16).
- **Which settings directory.** The executor's own, for every run. A start whose environment names another in `SANDBOX_SETTINGS_DIR` is refused (USR-24); one that does not set the variable names no other.
- **What a resume goes by**, whichever driver asks for it, `run.sh --chat --resume` among them: the model and effort last picked, as the record has them (SET-75).
- **The demo's lock** is that of the project and the branch the plan has, whatever the start named: for a project group's run on a project, and for a resume that names no project, run.sh's too; of a resumed group's run they are its record's.
- <a id="a-run-without-a-session"></a>**A run without a session.** `runs.command()` is also a process of its own, itself the driver: it works the plan out, does the run and exits with the run's exit status, 1 where the plan is refused (USR-06).
  No driver of the sandbox starts one so; its tests do. Such a run has no session, so its process hands its plan with the driver's op `hand_plan`, which puts the files in the secret of an executor's container and answers an id for `open_run` to name as `session`; it is let go
  of where no run is opened with it within 60 s. For the tests' sake too, `open_run` without a `session` gives the run such an id itself, and `start` takes a session that is no run by its `argv`, in place of `args`.
- **Which settings directory a run's process names to the polling service** (POLL-22): the plan's `user.settings_dir`, in its `hello`. The run needs that service to make
  its branch. The name gives nobody anything: the service compares it with its own and opens nothing by it, so whoever names another is refused, and
  whoever names the service's own is served what every client is.
- **`run.sh --chat`** starts such a session as every driver does, prints its id as soon as the service has answered the `start`, on a line of its own, and stays until the session has ended. Then it prints
  the session's `boot` events, what the run printed that was no event of its chat, since with the id alone a run that failed would not say why.

## The plugin interface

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
| `driver.json` | — | read by the installers and root's program: `launchers`; `flags`, each with the option of [the stack's](../../../../spec/ARCHITECTURE.md#the-stacks-options) it becomes and the flags it excludes; `containers`, the driver's containers of the stack, and `networks`, those of its own that they are on (CMP-14); `published`, in one driver's manifest alone: which of its containers has its port published, at which network, and which one stands in front of it with a sign-in (STK-10). Read by CI and the check of names: `pages`, that the driver hands out the pages (CI-53), and `ordinaryWord`, that its name is a word of the language too (CMP-09) |
| `setup.sh` | you | `install.sh`'s install hook, for what a manifest cannot declare; no driver has one any more |
| `main.py` | you | the program: the cli's on the host, the others' in their containers, whose command and networks their manifest has (`containers`, CMP-14) and whose mounts root's program adds (STK-30) |

## Feature mechanics

| Feature | Where |
|---|---|
| The run's branch | worked out once by the driver interface (`runs.py`) and kept with the run (SET-78); the plugin that clones reads `RUN_BRANCH`, a driver the kept name |
| A pull request's run | the run's record keeps the branch it works on, its project, role and parent (SET-82, SET-83), and its target branch as resolved at creation, `{branch}` expanded, or that it is the default branch (SET-88); the web UI looks a pull request's head branch up among the records: **Resume** the top orchestrator run, else **Continue on this branch** |
| Deferred forget | deleting a run's last session forgets it, or keeps it marked deleted while an open item is listed on its branch or a child of it is kept (SVC-53..SVC-56); the sweep's container alone forgets a kept run later (SVC-57..SVC-65), since no service daemon calls another (rule 8) |
