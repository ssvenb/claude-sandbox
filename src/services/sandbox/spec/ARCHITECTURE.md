# Architecture of `src/services/sandbox`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../../spec/ARCHITECTURE.md#layers).

<a id="the-session-daemon"></a>
## The sandbox service

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  drv["drivers"] -- "start · list · attach · prompt<br/>stop · remove · watch · settings" --> svc["sandbox service<br/>daemon.py, sessions.py"]
  svc -- "plan · settings · watch" --> exe["the stack's executor"]
  svc -- "starts" --> run["the run's container:<br/>holder.py, under it the run's process"]
  svc -- "starts" --> job["the run's executor's container:<br/>the run's job"]
  svc -- "starts" --> agent["the agent's container"]
  svc -- "starts" --> tied["containers tied to the session:<br/>demos, editors, plugins' processes"]
```

```mermaid
sequenceDiagram
  participant D as driver
  participant S as sandbox service
  participant H as holder
  participant P as the run's process
  participant J as the run's job
  participant A as agent's container
  D->>S: start
  S->>H: the run's container, on its networks
  H->>P: starts it, keeps what it prints
  P->>S: open_run, hold_run, as on every service it needs (SVC-76)
  S->>J: the run's executor, its host stages
  P->>S: run_container (SBX-03)
  S->>A: builds the image, starts it with the run's spec
  A-->>P: terminal or pipes, through the service (SBX-10)
  Note over S,A: the agent's container or the run's process ends
  S->>S: tied containers removed (SBX-14)
  S->>J: on_exit hooks (SBX-04)
  S->>S: containers, secrets, networks removed (SBX-33, NET-07)
```

| Kind of session | |
|---|---|
| chat | on pipes, its conversation understood and folded |
| terminal | raw bytes, kept by the holder |

| Demos | |
|---|---|
| one for each branch | `sessions.demo_locks` |

| A session's summary has | |
|---|---|
| `mirror` | the volume of the run's mirror while the run is open and has one, else `null` |

### Ops of the driver

Beside the sessions' and the runs' four:

| Op | Takes → answers |
|---|---|
| `records` | `op`, `args`: a `record.*` operation of the [storage port](../../../orchestration/spec/ARCHITECTURE.md#the-storage-port) with its fields, passed through as `runtime` passes the runtime port's, for the collections `run-records` and `offers` alone → the port's answer, or its error's kind and message; any other collection or operation is `refused` (SBX-17, SBX-18) |
| `sweep` | nothing → a stream: its first answer says that the caller holds the sweep, until its connection ends; a second caller meanwhile gets `conflict` (SBX-19) |
| `sweep_requests` | nothing → a stream, the sweep's container's, which lives as long as it: `{"sweep": id}` for each sweep that somebody asks for (SBX-55) |
| `sweep_said` | `id`, `line` or `exit` → nothing: what the sweep prints, and how it ended |
| `sweep_now` | nothing → a stream of `{"line"}`, last `{"exit"}`: run.sh's `--sweep-runs` |
| `settings` | what [the worker `settings`](../../../interfaces/driver/spec/ARCHITECTURE.md#the-settings-worker) takes of the driver's, without `id`, `of` and `held` → its `ok`, or its error's kind and message (USR-19); the service keeps what the worker says is to be kept. The credentials service has the same op for the authentications |
| `entered`, `changes`, the stack's executor's alone (SEC-147) | nothing → `{held: {<name>: what it holds}, versions: {<name>: its version}}`, all the settings; `names` → a stream: `{<name>: its version}`, then `{"changed", "version"}` each time one is another (USR-05) |
| `run_plugins` | `run` (a run's id on the services) → the names of the plugins the run started with, from the `ENABLED_PLUGINS` its `open_run` was given, or `null` where no such run is open; nothing else of the run's environment, which holds its secrets |
| `declarations` | `run`, `wait` (seconds, at most 60) → `{credentials, providers}`, what the run's plugins and agent declare (CRED-13), once its job has loaded them; `null` until then; `failed` with why where one could not be loaded, or the job ended first |
| `go` | `run` → nothing: the run is open on the services its hooks call, which may run now (SBX-01) |
| `host_stages` | `run`, `wait` → `true` once the job's host stages are done, `null` until then; `failed` with why where a hook stopped the run. The run's process asks for it before the first mints, which come after the host stages and before the image's build (CRED-06) |
| `run_container` | `run`, `tty` (whether the run's process is on a terminal), `size?` (`[rows, columns]`), `start?` (`{out, err}`: the bytes it has of each output, as `workload.attach` takes them), `known?` (the plan's, INST-136: `{projects, groups}`: the names there are, `null` for those that cannot be read; the service goes by the last it was told) → [a stream both ways](#asking-for-the-runs-container) (SBX-03, SBX-10, SBX-31) |
| `runtime_ready` | nothing → whether the runtime answers (after a boot it may take a while); which one is the service's own to choose (RTM-02) |
| `remove_container` | `container` → whether there was one, removed now, running or not: what stops a run whose process cannot |
| `page_command` | `run`, `plugin`, `name`, `arg?` → the JSON the command prints (SBX-22) |
| `page_server` | `run`, `plugin` → where the driver reaches the server, `{"host", "port", "secret"}` (SBX-23) |
| `hand_plan` | `plan` → `{session}`: the plan of [a run without a session](../../../interfaces/driver/spec/ARCHITECTURE.md#a-run-without-a-session), for its `open_run` to name. The tests' alone |

| Op of the run's job, as its agent | Takes → answers |
|---|---|
| `declared` | `credentials`, `providers` or `error` → nothing |
| `go_wait` | `wait` → whether its hooks may run: `go` was said, the mirrors of runs that are over are gone (MIR-11) |
| `turn` | `owner?`, `label?`, `siblings?`: whose hooks run now → nothing |
| `staged` | `error?`: the host stages are done, or stopped → nothing |
| `exit_wait` | `wait` → whether its exit hooks are to run |

<a id="asking-for-the-runs-container"></a>
### Asking for the run's container

`run_container` answers `{"ok": {"name": …}}`, then a stream both ways; asked again after a restart it builds and starts nothing twice:

| The service's events | The run's process's lines |
|---|---|
| `{"build": <base64>}`: what the image's build prints, as it prints it | `{"in": <base64>}` |
| `{"started": true}`: the container is there, started now or before | `{"size": [rows, columns]}` |
| `{"out": <base64>}`, `{"err": <base64>}`: its outputs, each from its own byte of `start` on; a terminal's one output is `out` | `{"signal": <number>}` |
| `{"took": <n>}`: the container has the first `n` lines `in` of this connection. A service that stops says it once more as its last event; what it had not taken the run's process sends the next service, so that no input is lost or doubled | |
| `{"exit": <status>}` or `{"failed": {kind, message}}` (a hook stopped the run, the build or the start failed), then the stream's end | |

### A session's holder

`holder@<session>`, its one op `hold_session {session, end}`, answered `{"from": <byte>}` (SBX-27 to SBX-29):

| The holder sends | The service sends |
|---|---|
| `{"o": <base64>}`: what the process prints | `{"have": <byte>}`: what is in the session's log |
| `{"exit": <status>}` | `{"end": true}`: its exit is taken |
| | `{"in": <base64>}`, `{"size": [rows, cols]}`, `{"eof": true}`, `{"hangup": true}` |

| | |
|---|---|
| A session is stopped | by `hangup`; an absent holder is told when it is back |
| A refused holder | hangs its process up itself, and gives it 75 s |

## A run's states

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  START(( ))
  Starting(["<b>Starting</b>"])
  Open(["<b>Open</b>"])
  END_(("gone"))
  Closing(["<b>Closing</b>"])
  Ended(["<b>Ended</b>"])
  START -- "start" --> Starting
  Starting -- "open_run" --> Open
  Starting -- "it never came up<br/>(SBX-35)" --> END_
  Open -- "close_run, or nobody<br/>holds it" --> Closing
  Closing -- "its job has ended, or is<br/>taken as ended (JOB-12)" --> Ended
  Ended -- "containers, secrets,<br/>networks removed" --> END_
```

| While closing | |
|---|---|
| still taken | `jobs`, `job`, `exit_wait`, `runtime`, `register_container` (SVC-31) |
| refused | everything else about the run; `hold_run`: `not_found` |
| a resumed run | another session, with containers, secrets and networks of its own; its job waits (SBX-26) |

| A run is alive by | Says |
|---|---|
| the connections its processes hold | first, without asking the runtime |
| `workload.watch` | that a container never came up (SBX-35), its exit status (SBX-34), which still run as the service starts |

**One run ID, one run at a time** (INST-147, INST-148): `sandbox-<RUN_ID>`

| The other run of that run id | The one that opens |
|---|---|
| is open, its container running or not made yet | is refused in `open_run`, before it has a job, a plan or a record: `the container sandbox-<RUN_ID> runs already: it is another run's`. An open run claims its run id, in one step, so of two that open at once one is refused. The container alone would be too late a sign: the hooks and the image's build come first, may take minutes, and already write into what the other has |
| has closed and still ends | is opened, and its job waits until that has ended, after a restart of the service too |

<a id="a-services-container-made-anew"></a>
## A service's container made anew

SVC-38, NET-06:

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
| the drivers and the stack's executor | every service, on `services`; run.sh the sandbox service, at `127.0.0.1` | as before |

| Time | For |
|---|---|
| 30 s | the sandbox service's own wait for holders, runs and executors, once it is on the runs' networks (SBX-28) |
| 10 s | connecting a started service to the open runs' networks |
| 90 s | the other services' wait for a run nobody holds (SVC-37); the run's process's for the sandbox service |
| 30 s | a client's wait in a run's containers, in place of 10 s (SVC-08); a holder or executor that has never connected (SBX-35) |

<a id="a-prompt-on-its-way"></a>
## A prompt on its way to the agent

SBX-44, SBX-45, SBX-52:

```mermaid
sequenceDiagram
  participant D as driver
  participant S as sandbox service
  participant B as the agent's chat bridge
  D->>S: prompt
  S->>S: saves it with the conversation, numbered n
  S-->>D: taken, queued
  S->>B: the line, with n and its digest
  alt whole, and the next in order
    B-->>S: {"type": "got", "n"}
    S-->>D: sent
  else damaged, early or doubled
    B-->>S: got of the last it took
    S->>B: every line not confirmed
  end
  opt the session ends first
    S-->>D: undelivered
    S->>S: the run's next chat takes it over
  end
```

| | |
|---|---|
| A line | `{"n": "<SHA-256 of the rest>", "type": "prompt", …, "n": 7}`: the later `n` counts for a JSON parser |
| Sent again | as the holder connects anew, as `got` says one is missing, after 10 s without one (doubled while the agent is silent) |
| A bridge that confirms | says `"confirms": true` in its `hello`; for another no line is numbered |
| Cannot be saved | a prompt: `failed`; another command: goes once, without a number |
| Resumed in a terminal | kept for the run in `undelivered`, shown by its next chat, not handed on |
| Kept by | the service alone |

<a id="an-agents-sign-in"></a>
## An agent's sign-in

AGS-16, AGS-17, SBX-57, SBX-58:

```mermaid
sequenceDiagram
    participant W as web UI
    participant A as agent service
    participant X as job in the stack's executor
    participant S as sandbox service
    participant C as sign-in's container
    W->>A: sign_in
    A->>X: agent-sign-in AGENT
    X->>S: agent_command (the manifest's signIn)
    opt no image of the agent yet (SBX-58)
        S-->>W: what the build prints, over the job and the agent service
    end
    S->>C: started from the agent's image, with a way out
    C-->>W: the link, the same way back
    alt the page ends on a code (signInCode: asked)
        W->>C: the code, the same way there
    else the command shows one (signInCode: shown)
        C-->>W: the code with the link, which the user types in at the page
    end
    C-->>S: exit status 0, the login file
    S-->>X: both, and the container and its network removed
    X->>A: the login, kept under its lock (agent_login_put)
    X->>X: the after-sign-in hooks
    X-->>W: signed in
```

| `agent_command`, for `agent:<name>` alone | |
|---|---|
| takes | `command`; `env`, the proxy variables; `login`: `{path, data?}`, the login file's place and, for the check, its content; `build`: whether an image may be built |
| answers, a stream | `{"build"}`, `{"out"}`, last `{"exit", "login"?}`; to it `{"in"}` |

| The sign-in's | |
|---|---|
| image | the newest built for a session of the agent; with none `claude-agent:<agent>-sign-in-<hash>`, without plugins |
| container | `claude-sandbox-sign-in-<id>`: user `node`, `unprivileged`, `reaper`, `host_services`, an outbound network of its own; no mount, token or key (SEC-132) |
| login, certificates | in and out by `workload.exec`, never a mount, never in what is printed |
| time | the job's; the check 60 s; the link 60 s from when the image is there |
| limit | its image has none of the certificates that a plugin adds |

<a id="what-a-plugin-may-ask"></a>
## What a plugin may ask of the runtime port

SBX-11, SBX-40 to SBX-43:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  p["a plugin or the agent of a run"] --> q{"runtime, register_container,<br/>start_process: what?"}
  q -- "networks, volumes, secrets,<br/>a stream, a path of the host" --> no["refused"]
  q -- "a workload of the run's own<br/>(SBX-43)" --> own["asked of the port"]
  q -- "any other workload" --> nf["not_found"]
  q -- "a new container" --> chk["its name, labels, image<br/>and mounts checked"]
  chk --> made["started; its networks made<br/>by the sandbox service (NET-03 to NET-05)"]
```

| In `register_container`'s spec | The container |
|---|---|
| `outbound` | has a way out |
| `served` | the web UI reaches it: a demo, an editor |
| `reached` | a process of the plugin's own reaches it, by its name (RTM-07) |

| In place of | A plugin has |
|---|---|
| a stream | `workload.inspect`, `workload.log`, `workload.exec` |
| volumes' and secrets' operations | `plugin_volume`, `workspace_mirror`, `pass_volume`, `pass_data_dir`, `pass_files`, `put_credential` |

### Mounts

A container of a plugin's mounts what it was handed, and nothing else (SBX-42):

| Source | Handed by | Mounted |
|---|---|---|
| `plugin/<itself>/<RUN_ID>/<name>` | `plugin_volume(name)` | as it says |
| `workspace/<RUN_ID>` | `workspace_mirror()`, to each plugin that asked | as it says |
| `home/<the run's agent>/<RUN_ID>` | the agent service (`agent_home`, `agent_home_spec`), which the sandbox service does not see: known by its name | as it says |
| the volumes and secrets in a spec, each with the `path` or `keys` it has there | `plugin_spec(…)`: what that plugin passed for the containers beside the sandbox, and the project's data | writable only where it is there, so the project's data never (SBX-09) |

| Who | Mounts |
|---|---|
| a demo | the mirror, what the sibling plugins pass, where asked for the home copy |
| an editor's | the mirror, a volume of its own, its settings and its server's program as secrets |
| a virtual machine's | a volume of the plugin's own |
| a plugin's process | the sandbox service's secret alone |

### Names, labels and images

SBX-46, SBX-51, SBX-53, SBX-54:

| | The sandbox's own |
|---|---|
| names of containers | `sandbox-<RUN_ID>` (6 hexadecimal digits, and nothing after them); `claude-sandbox-run-…`, `claude-sandbox-executor-…`, `claude-sandbox-plugin-…`, `claude-sandbox-sign-in-…`; `claude-sandbox-<service>-<n>` |
| labels | `claude-sandbox.` followed by `owner`, `kind`, `service`, `session`, `run`, `home`, `container`, `tied`, `log`, `mounted`; on images `inputs`, `agent`, `name`, `file`, `host-image` and `arg.…`; `com.docker.compose.project` where its value is the stack's project, `claude-sandbox` ([why](../../../broker/spec/ARCHITECTURE.md#whose-a-container-is)) |
| names of images | `claude-sandbox-services`, `claude-sandbox-runs` and `claude-sandbox-drivers` (STK-38) and `claude-sandbox-web-server`, which the stack runs, a clone's by these very names and a release's with the registry before them (STK-05), and `claude-agent`, in every spelling Docker takes for them. A plugin's image is called `claude-sandbox-<name>`, with a tag or without, which Docker takes for nothing else |

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  req["a recipe, never a context"] --> early{"the request: a reserved name or label,<br/>another reader of the recipe?"}
  early -- "yes" --> no["refused, nothing built"]
  early -- "no" --> build["built, in its turn over the image's name"]
  build --> look{"the image: one of the sandbox's<br/>labels or names, inherited too?"}
  look -- "yes" --> rm["removed, refused"]
  look -- "no" --> rec["recorded in built-images (SBX-63)"]
  rec --> start["each container looks at its image once more"]
```

### The end of a built image

SBX-63 to SBX-66:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  START(( ))
  Current(["<b>Current</b>"])
  Replaced(["<b>Replaced</b>"])
  Unused(["<b>Unused</b>"])
  END_(("gone"))
  START -- "built or used for the<br/>run's project or project<br/>group" --> Current
  Current -- "another is current under<br/>the same name, or its<br/>project or group is gone" --> Replaced
  Replaced -- "no run and no container<br/>needs it" --> Unused
  Unused -- "its name taken by an<br/>empty image, then<br/>removed, its record last<br/>(SBX-64)" --> END_
```

| | |
|---|---|
| Looked for | as a session starts and as its container ends (INST-46, INST-137) |
| Stays | an image without a record |
| Known gap | a container the service is not shown: its owner's label overridden, or another uid's |

## Containers tied to a session

SBX-13 to SBX-16, SBX-38, SBX-48, SBX-56:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  START(( ))
  Starting(["<b>Starting</b>"])
  Tied(["<b>Tied</b>"])
  END_(("gone"))
  Ended(["<b>Ended</b>"])
  Ending(["<b>Ending</b>"])
  START -- "register_container or<br/>start_process, a random<br/>label kept" --> Starting
  Starting -- "started, known by its ID" --> Tied
  Starting -- "the service was killed,<br/>removed by that label" --> END_
  Tied -- "its program ends" --> Ended
  Tied -- "the session ends" --> Ending
  Ending -- "removed by its ID, a<br/>plugin's process after<br/>SIGTERM and 30 s at most" --> END_
  Ended -- "removed or replaced" --> END_
```

| Who | Asks | Of |
|---|---|---|
| what lists a run's changed files | `workload.exec` | its run's agent container |
| what starts a demo | `workload.inspect` | its run's agent container, until it runs; its demo, which it registered |
| what starts an editor's server | `workload.inspect`, `workload.log` | the container it registered: its address, and the line it prints once it listens; `not_found` it takes as ended |
| a plugin with a process of its own | `workload.inspect`, `workload.log` | that process's container, which it started with `start_process` |

<a id="what-a-runs-containers-find"></a>
### What a run's containers find

Beside [their plan](../../../interfaces/driver/spec/ARCHITECTURE.md#what-a-runs-containers-are-handed):

| Container | In `CLAUDE_SANDBOX_SERVICES` | At `/run/claude-sandbox`, a read-only secret | Else |
|---|---|---|---|
| the agent's | `credproxy`; `delegation` where the run orchestrates, by which its tools tell that they are there | `token`; `plugin-<name>` for each plugin's process that serves it: that one's secret, 64 hex digits (SBX-39). It is reached at `<name>`, the plugin's | `/run/credential-proxy/<set>/routes`, a line `<port> <route> <brief>` for each route: `credential_proxy_serve` hands it on with `pass_files` |
| one beside it that takes routes | `credproxy` | `token` | the same file for its own routes, by `sibling_pass("pass_files", …)`. A container that mounts one takes routes: the sandbox service knows it by that (SBX-36, NET-03) |
| a plugin's process | every service | `token`; `secret`, where it serves the agent | the files it names of the run's plan at their places in `/tmp/plan`, laid out as in the executor's container before its program starts; a file of USR-13 is put anew here too |
| an editor's, or another page server's | none | nothing | its server's secret, in its environment |
| one that a plugin's process reaches (`reached`) | none | nothing | what the plugin hands it in its environment; that process at an address of their network, where it takes no request without its secret (SEC-115) |

| `start_process(name, command, files=[…], serves=port)` | |
|---|---|
| `command` | a list, its program in the plugin's own directory |
| `files` | variables of the plan's `paths`; one that leads to nothing adds nothing |
| answers | `claude-sandbox-plugin-<session>-<plugin>-<name>` |
| a name whose process runs; has ended | `conflict`; replaced (SBX-56) |
| a run that has closed | `refused` (SBX-16) |
| serves the agent | one process of a plugin at a time |

| At the run's end | At most |
|---|---|
| the exit hooks start | after 3 s (SBX-14, PLG-41) |
| a plugin's process is gone | after 30 s |
| the exit hooks are through | after 60 s (SBX-05) |
| other services end the run's connections | 1 s after it closed there (SVC-35) |

### Page servers and demos

SBX-22, SBX-23, SEC-114:

```mermaid
sequenceDiagram
  participant W as web UI's server
  participant S as sandbox service
  participant J as page server's job
  participant C as its container
  W->>S: page_server: run, plugin
  S->>J: {"port", "secret"}
  J->>C: register_container, served
  J-->>S: {"host", "port"}, once it accepts connections
  S-->>W: {"host", "port", "secret"}, kept with the run
  W->>C: requests, with the secret
```

| | |
|---|---|
| A page server's output | `page-logs/<plugin>` of the run's directory |
| A demo knows itself | by `SANDBOX_DEMO_NAME`, `<RUN_ID>-<port>` |
