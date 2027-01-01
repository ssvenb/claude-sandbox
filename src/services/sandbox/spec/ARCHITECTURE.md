# Architecture of `src/services/sandbox`

How `src/services/sandbox` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## Layers

<a id="an-agents-sign-in"></a>
### An agent's sign-in

The agent's program is in the agent's own image alone (STK-33). So its sign-in and its sign-in check run in a container made from that image (AGS-16, SBX-57). Only the sandbox service can start one, and no service calls another, so it is the job of the stack's executor that asks for it, as `agent:<name>`:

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

| | |
|---|---|
| **The op** | `agent_command`, of the sandbox service, for an agent's code without a run alone (`agent:<name>`, SVC-27): `command`, a list; `env`, the proxy variables of the environment file; `login`, `{path, data?}`: where in the container's home the login file belongs, and for the check what it holds; `build`: whether an image may be built. A stream both ways: `{"build"}`, `{"out"}`, last `{"exit", "login"?}`; to it `{"in"}` |
| **What names the command** | the job, which reads the agent's manifest. The service reads no agent's manifest and starts nothing of an agent's itself (SVC-83): it runs a command it is handed in a container, as for `run.start_process` |
| **The login's place** | the manifest's `login`, a path below the container's home; outside such a container it is a blob of the agent service's (AGS-08), and nowhere on the host. So nothing of the core says where an agent's program keeps its login |
| **The image** | the newest built for a session of the agent (`image.list`, by the label of its agent). With none, a sign-in's own: `claude-agent:<agent>-sign-in-<hash>`, the same Dockerfile with `AGENT` and an `ENABLED_PLUGINS` that names no plugin. A later session's build finds its layers up to the plugins' in the build cache. It is an old image once the agent has one of a session (INST-136) |
| **The container** | `claude-sandbox-sign-in-<id>`, a name of the sandbox's own (SBX-46); the image's user `node` and not its entrypoint, `unprivileged`, with a `reaper`; an outbound network of its own, made for it and removed with it; `host_services`, for a proxy on the host. No mount, no token, no key (SEC-132) |
| **How the login gets in and out** | by `workload.exec`, on a command's input and output, while the container's own program holds it open: never as a mount, and never in what that program prints, which Docker keeps as the container's log. The host's certificate authorities (STK-16), as the service's own container was handed them, go in the same way, and the variables that name them |
| **How long** | as long as the job: until the code came and the sign-in ended, or another sign-in of the agent took its place. The check has 60 s |
| **The page** | `sign_in` answers a stream: `{"building": <text>}` while an image is built, then `{"link"}`, the last, or, of a command that shows a code, `{"link", "code"}` and at the end `{"signed_in"}`. Its 60 s for the link begin once the image is there. The tab that a click opens would stay empty for minutes, so the page closes it at the first `building`, and shows the link in the dialog |

The sandbox service has the login in its memory as it passes it on. That gives whoever took that service over nothing new: with the service key it could have it from the agent service already ([what it can reach](../../../broker/spec/ARCHITECTURE.md#what-the-sandbox-service-can-reach)).

**Limit.** An image built for a sign-in has none of the certificates that a plugin adds to a run's. Behind a proxy that opens TLS, its build cannot fetch the agent's program; the user then starts a first session with a token of the agent's in a profile, whose image the next sign-in takes.

<a id="the-session-daemon"></a>
### The sandbox service

```
 driver (the web UI's server, run.sh)                the driver interface's sessions.py, terminal.py
      │  start (arguments and environment, USR-02) · settings · list · attach · prompt · tell · stop · remove · watch    (the driver alone)
      ▼                                              ── plan · settings · watch ──► the stack's executor
 sandbox service   daemon.py, sessions.py            in its container of the stack
      │  every session: who it is (its run, its starter's project, role and branch),
      │  and a chat's conversation: its events folded, the prompts typed before its agent
      │  was ready, the question that is open, its side chats
      │  the run's networks (network.create, .connect) · every container of the run (workload.run, .watch)
      ▼
 the run's container ── holder.py    keeps what the process prints, takes what it is sent; on pipes (a chat) or on a
      │                              terminal of its own (a run started in a terminal); connected as holder@<session>
      ▼
 the run's process ── open_run on every service it needs, then hold_run: a connection as long as the process (SVC-76),
      │               on which the sandbox service hands it its job's output (SBX-20)
      │        the run's executor's container ── the run's job (the run's agent.py and plugin.py hooks, each with its
      │               own token; their run.pass_* · put_credential · data … go to the services)
      ▼  once after_host_stages are done, it asks for the run's container (SBX-03)
 sandbox service ── builds the image, starts the agent's container with the run's spec, detached, its input open
      │             (workload.run), and carries its terminal or pipes to the run's process and back, from the byte that
      ▼             process has reached in each output (workload.attach, SBX-10)
 the agent's container; once it is gone or the run's process ends, the session's tied containers are removed (SBX-14),
 then the run's job runs the on_exit hooks and ends (SBX-04), then the run's containers, secrets and networks go (SBX-33, NET-07:
 the networks once the plugins' processes are gone too, which have 30 s, SBX-38)
```

There are two kinds of session: a *chat* (on pipes, conversation understood) and a *terminal* (raw bytes, kept by the holder).
A session's summary, which `list` and `watch` give a driver, has beside who it is and how it stands its run's `mirror`: the name of the volume of the run's mirror while the run is open and has one, else `null`. A driver sees none of the mirrors itself, and learns from this alone whether the run's page commands can be asked for.

**Why the run's process asks, and does not start the container itself.** Whoever starts a container needs the runtime's door, the
broker's socket. So the sandbox service alone does it (SEC-111). A restart of the service still ends no session: the agent's
container runs on, its input stays open, the runtime keeps what it prints, and the run's process asks again and goes on
from the byte it had reached in each output (SBX-10, RTM-16). A build that was cut short is asked for again, and Docker's build cache makes that cheap (SBX-31).
Images are built one at a time by the one daemon, so there is no lock file. Which projects and project groups there still are, which
decides what images are old (INST-136), the driver says with each start.

<a id="a-services-container-made-anew"></a>
**A service's container made anew** (SVC-38, NET-06). No container of a run is the stack's, so none ends with a service's. A container the runtime starts again after a crash keeps its networks; one that is made anew
is on `services` alone, until the sandbox service has connected it:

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

- **The numbers fit together.** Docker starts a crashed container again after 0.1 s, twice as long each time it fails within 10 s, and at most after 60 s (STK-04). A service's own absence closes nothing: its time begins with its start. What could close a run is
  another service waiting for a sandbox service that is away: 60 s until that starts, 10 s to connect, so the others wait 90 s. The sandbox service's own 30 s begin once it is on the runs' networks.
- **A client in a run's containers** waits 30 s for a service in place of 10 s (SVC-08), and the run's process 90 s for the sandbox service while it starts its run: a hook's call then outlasts an update. One already under way when the service goes fails as ever (SVC-80).
- **A holder or an executor that has never connected** is no lost one: starting a container takes longer than 10 s on a slow disk. SBX-35 gives it 30 s from its start.

**Is a run alive?** Two signals, side by side. The connection its processes hold is the first: it is there without asking the
runtime, and it ends within 0.03 s of their container (lab/033). `workload.watch` is the second, for what a connection cannot say: that a
container never came up (SBX-35), with which status it ended (SBX-34), and, as the service starts, which runs' containers still run,
without waiting 30 s for each to connect: after a reboot none does, and the chats are resumed at once. Neither notices a process that hangs while its container runs; the user stops that session.

**A run that ends.** The run closes, but its job still has its `on_exit` hooks to run. So the service keeps the run's record,
marked as closing, until the job has ended or is taken as ended (JOB-12), and until then takes `jobs` and `job` from the run's
executor, and `exit_wait`, `runtime` and `register_container` from the run's agent and plugins (SVC-31); every other op about
the run is refused. A daemon that restarts meanwhile takes the closing run back with the open ones, for its executor to
connect to, but does not open it again: `hold_run` answers `not_found`. `close_run` answers once the job has ended.
The executor's container ends by itself then; it has up to 17 s for it before it is removed, so that what the job left has its 5 s (JOB-11).
A run may be resumed meanwhile: that is another session, whose job waits (SBX-26), but whose container, network and secrets are there at once. So all of these are named and labelled by
the session (`claude-sandbox.session`, beside the run and the `HOME`), and what the end of one session removes is never the next one's (SBX-33, NET-07).

**A session's holder** has the token of `holder@<session>` in a secret of the run's container, which it reads before it starts
the run's process. Its one op is `hold_session {session, end}`, a stream and the only op of a holder: `end` is the byte its output
reaches, and the first answer, `{"from": <byte>}`, says from which byte on to send it. Then the holder sends lines on that
connection, `{"o": <base64>}` for what the process prints and `{"exit": <status>}` once it has ended, and gets the event
`{"have": <byte>}` for what the service has put into the session's log (it keeps the rest itself, SBX-27), and the events
`{"in": <base64>}`, `{"size": [rows, cols]}`, `{"eof": true}` and `{"hangup": true}`; `{"end": true}` tells it that its exit is
taken. The service keeps no process ID of a session, and removes nothing by a name that another run may have (INST-147). To stop a session it has the
holder hang up its process: the run's process then closes the run, which takes the containers tied to it along, its agent's among them (SBX-14), and what the run has of its own goes last (SBX-33). A holder that is away is told when it is back. A restarted service waits 30 s for the
holders of the sessions it keeps, and shows those sessions as running meanwhile (SBX-28).
A holder that is refused (SBX-29) hangs its process up itself and gives it 75 s, enough for the run's exit hooks. Its container is removed earlier only once the run has closed and its job has ended (SBX-33), when nothing is left to wait for.

<a id="a-prompt-on-its-way"></a>
**A prompt on its way to the agent** (SBX-44, SBX-45, SBX-52). The way has five hops (service, holder, the run's process, the service again, the agent's container), so the two ends settle it between them, and no hop in between has to:

| | |
|---|---|
| the service numbers | each line it sends a chat's bridge carries `n`, counted from 1 in each session. It keeps the line with the session's conversation (`lines`), saved before the driver is answered and before the line goes, until the bridge says it has it. A prompt that cannot be saved is refused (`failed`) and leaves nothing behind; another command (an interrupt, a model picked) then goes once, without a number, so that an agent can be interrupted though the disk is full |
| the line carries its digest | the SHA-256 of the rest of the line, in front as a first `"n"`, which the real `n`, last in the line, overrides for any JSON parser: `{"n": "<digest>", "type": "prompt", …, "n": 7}`. The run's process hands input on in pieces, and with one doubled or missing inside a text the line would still be valid JSON: a kill in the middle of a large prompt gave the agent a corrupted one |
| the bridge confirms | `{"type": "got", "n": <the last it took>}` for each line, in `commands()` of `chat-wire.mjs`, one place for every agent. It takes only the line after the last it took, and only whole: one it has already is confirmed again and dropped, one that comes too early or damaged is answered with `got` of the last |
| the service sends again | every line not confirmed, from the first on: as the holder connects anew, once as a `got` says that one is missing, and after 10 s without one while the agent is ready. Those 10 s double each time while the agent says nothing at all, so that a frozen one is not sent a big prompt hundreds of times; whatever it says sets them back |
| the page is told | a `user` event has `queued` until its line is confirmed, as one written before the agent was ready has it. Then whoever listens gets `{"type": "sent", "id"}`, and the event moves behind what came meanwhile; if the session ends first, `{"type": "undelivered", "id"}` before the `exit`, and the event has `undelivered` in place of `queued`. The page says "Waiting" 2 s after it was accepted, and "Not delivered" |
| the session ends | what was not confirmed is not delivered. The run's next session takes it over with the prompts that waited (`carry()`), under numbers of its own, and is saved with them before the old one is forgotten; a service that starts and finds both drops the old one. So a kill in between loses none and gives none twice |

- **Who keeps a prompt.** The service alone. A holder and the run's process have in memory what they are handing on, and it goes with them; the service's copy counts until the bridge has confirmed. The holder keeps output, never input (SBX-27).
- **Which bridge confirms.** A bridge says so in its `hello`, `"confirms": true`, which `chat-wire.mjs` adds for every agent (`ready` may come before a bridge reads its first line). The service numbers the lines of such a one alone.
- **A line cut short** by a service that went is one the bridge cannot read, with what follows on it: it drops that, and what is missing is sent again.
- **The one gap.** Where a run's process is killed while a confirmation is on its way, the resumed session gets that prompt again: it counts as not delivered though the agent had just taken it. No bridge takes a prompt twice within a session, and none is lost. SBX-44 promises "none twice" for the session, and SBX-45 says what comes after it:
  a prompt twice is better than one lost.
- **Resumed in a terminal** (SBX-52). A terminal session has no conversation to hand a prompt into, and the old session goes with its conversation as the run is resumed. So the prompts are kept for the *run*, not by the terminal session: in the sandbox service's collection `undelivered` ([What each service keeps](../../../orchestration/spec/ARCHITECTURE.md#what-each-service-keeps)), by the chat that ended without them, written before the terminal's session
  is and before the chat's goes. The run's next chat session starts its conversation with them, marked `undelivered`, and does not hand them on: the user went on without them, and can send one again. Once that session is kept, the collection lets go of them, as it does when the run is deleted for good.

`got` comes with the process's output, which is never lost (SBX-27), so a line is confirmed for good. What is typed into a terminal session has no bridge: a service that stops hands each holder what it has for it, a deleted session's too, for 2 s at most, before it ends the connection. All that a daemon does as it stops has to fit into the 10 s Docker gives a container, whatever its clients do meanwhile.

**Page commands and servers.** The driver interface asks for them with the names of the run, the plugin and the command
(SBX-22, SBX-23), never with a command line; the ops are in the table below. The answer to a server's says where the driver
reaches it, `{"host", "port", "secret"}`. The web UI's container is on that server's network with its
container alone, so no process of the host reaches it, nor it the host. Its secret stays all the same (SEC-114): that nobody else is there is the network's word alone. A
server outlives a restart of the web UI server.

**The mirrors of runs that are over** (MIR-11) the sandbox service removes itself as it opens a run: it knows which runs have a
session. `volume.remove` takes what a user of the agent's own containers wrote there too (RTM-11).

<a id="asking-for-the-runs-container"></a>
**Asking for the run's container.** `run_container` answers `{"ok": {"name": …}}` at once and then sends what comes, in its order:

| The service's events | The run's process's lines |
|---|---|
| `{"build": <base64>}`: what the image's build prints, as it prints it | `{"in": <base64>}` |
| `{"started": true}`: the container is there, started now or before | `{"size": [rows, columns]}` |
| `{"out": <base64>}`, `{"err": <base64>}`: its outputs, each from its own byte of `start` on; a terminal's one output is `out` | `{"signal": <number>}` |
| `{"took": <n>}`: the container has the first `n` lines `in` of this connection. A service that stops says it once more as its last event; what it had not taken the run's process sends the next service, so that no input is lost or doubled | |
| `{"exit": <status>}` or `{"failed": {kind, message}}` (a hook stopped the run, the build or the start failed), then the stream's end | |

It waits for the job's host stages itself. Asked again, it does what is still to be done: nothing is built or started twice, since the service keeps with the run that
it made the container; one that is there is started or attached to, and one that ended is heard to its end. A stream that ends without `exit` or `failed` means that the
service went: the run's process asks again each second, with what it has of each output. It hands on no end of input ([why](../../../orchestration/spec/ARCHITECTURE.md#no-end-of-input)).

**One run id, one run at a time** (INST-147, INST-148). The agent's container is named `sandbox-<RUN_ID>` after the run id alone, as are the home copy, the mirror and the run's record, while a run is its run id and its project, project
group or directory. So two runs with one run id are two runs, each with a session and an id on the services of its own, but they are never open at the same time:

| The other run of that run id | The one that opens |
|---|---|
| is open, its container running or not made yet | is refused in `open_run`, before it has a job, a plan or a record: `the container sandbox-<RUN_ID> runs already: it is another run's`. An open run claims its run id, in one step, so of two that open at once one is refused. The container alone would be too late a sign: the hooks and the image's build come first, may take minutes, and already write into what the other has |
| has closed and still ends | is opened, and its job waits until that has ended, after a restart of the service too |

A refused run owns nothing of that name: neither its end nor a stop of its session removes what the other has. A run opened without an executor has no job, and claims nothing.

**What the driver asks for beside the sessions and the run**: more ops of the driver alone, each with its wrapper in the service client.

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

The run's job has five of its own, as the run's agent: `declared` (`credentials`, `providers` or `error`: what it loaded), `go_wait` (`wait` → whether its hooks may run: `go` was said, and the mirrors
of runs that are over are gone, MIR-11), `turn` (`owner?`, `label?`, `siblings?`: whose hooks run now, so that what they pass is known as theirs), `staged` (`error?`: the host stages are done, or stopped)
and `exit_wait` (`wait` → whether its exit hooks are to run).

<a id="what-a-plugin-may-ask"></a>
**What a plugin may ask of the runtime port** (SBX-11, SBX-40..SBX-43). `runtime` passes on the operations on workloads and images and
`runtime.info`. It refuses those on networks, volumes and secrets and the two streams, and it and `register_container` refuse a workload that
names `networks`. The request's fields are checked first (RTM-03), so a wrong field is named as such. A plugin says of its container only
that it is to have a way out (`outbound`), that the web UI is to reach it (`served`: a demo, an editor) or that a process of the plugin's own is to (`reached`, that process's name: a virtual machine's), all three in the spec of `register_container`; the sandbox service makes the networks, for that container
alone (NET-03, NET-04), so no plugin puts a container on another run's network (NET-05) or makes one of its own.
A container that is `reached` is made on its network, and the process's container is connected to it before `register_container` answers, so that the plugin's process finds it at its name (RTM-07). The network is called after the container, so one registered again
under its name has the same one, and the process's container has one network more for each such name, not for each start. The two containers can tell the networks they are on apart only by the whole block, a `/28` (lab/058).
In place of a stream a plugin asks `workload.inspect` and `workload.log` again, and has its input taken by `workload.exec`.

Volumes and secrets a plugin has through the helpers alone: `plugin_volume`, `workspace_mirror`, `pass_volume`, `pass_data_dir`, `pass_files`,
`put_credential`. Their operations are refused for its own volumes too (SBX-41): the sandbox service makes one, and removes it when the run is deleted for good
(SBX-37), and a hook is told no path of the host (MIR-08). In the `mounts` of a container it starts, by `runtime` or `register_container`, a plugin or
the agent names only what it was handed (SBX-42):

| Source | Handed by | Mounted |
|---|---|---|
| `plugin/<itself>/<RUN_ID>/<name>` | `plugin_volume(name)` | as it says |
| `workspace/<RUN_ID>` | `workspace_mirror()`, to each plugin that asked | as it says |
| `home/<the run's agent>/<RUN_ID>` | the agent service (`agent_home`, `agent_home_spec`), which the sandbox service does not see: known by its name | as it says |
| the volumes and secrets in a spec, each with the `path` or `keys` it has there | `plugin_spec(…)`: what that plugin passed for the containers beside the sandbox, and the project's data | writable only where it is there, so the project's data never (SBX-09) |

Everything else is refused, whether it is there or not: another run's, a volume another plugin did not pass on, a service's secret, and
`credentials/<run>`, the plugin's own run's among them. The service keeps with the run what it handed to which plugin, so a page command or server, which has the plugin's
identity, may mount what its hook was handed. `sibling_pass` refuses what the helper it names refuses (PLG-71), so nothing becomes
"handed" by being passed on. What today's plugins and agents mount in containers of their own, from part 4.1 on:

| Who | Mounts |
|---|---|
| a demo | the mirror; what the sibling plugins pass (certificates, the project's data read-only, the routes, a secret); where its plugin asks for it, the home copy |
| an editor's | the mirror; its volume of its own; its settings, a secret: its hook passes them with `sibling_pass("pass_files", …)`, its page server takes that mount out of `plugin_spec` of its own name, and leaves out the project's data, which is in every such answer; its server's program, a second secret the hook passes, since the plugin's directory is in the runs' image and nowhere on the host |
| a virtual machine's | a volume of the plugin's own, by which its disk is on the disk and not in memory; it has the feature `kvm`, and [the Docker broker lets it forward nothing](../../../broker/spec/ARCHITECTURE.md#the-docker-broker) (SEC-149) |
| the other plugins, the agents | none: they start no container that names mounts. A process of a plugin's own (`start_process`) has one mount, the sandbox service's secret; the project's data and an agent's home copy are passed to the run's container (`pass_data_dir`, `pass_volume`) |

**No path of the host.** A mount's source is a volume or a secret and nothing else (RTM-19), so a request that names a path is refused by its field, before anything is looked up (RTM-03), and no helper takes one (SBX-08). A path would get past SBX-42: it could name the service key,
or a volume by its place. SVC-88 has the tests fail on host code that names one.

**Names, labels and images** (SBX-46, SBX-51, SBX-53, SBX-54). A plugin gives no container a name or a label by which the sandbox finds its own, and no image such a label, since each container of the image has it:

| | The sandbox's own |
|---|---|
| names of containers | `sandbox-<RUN_ID>` (6 hexadecimal digits, and nothing after them); `claude-sandbox-run-…`, `claude-sandbox-executor-…`, `claude-sandbox-plugin-…`, `claude-sandbox-sign-in-…`; `claude-sandbox-<service>-<n>` |
| labels | `claude-sandbox.` followed by `owner`, `kind`, `service`, `session`, `run`, `home`, `container`, `tied`, `log`, `mounted`; on images `inputs`, `agent`, `name`, `file`, `host-image` and `arg.…`; `com.docker.compose.project` where its value is the stack's project, `claude-sandbox` ([why](../../../broker/spec/ARCHITECTURE.md#whose-a-container-is)) |
| names of images | `claude-sandbox-services`, `claude-sandbox-runs` and `claude-sandbox-drivers` (STK-38) and `claude-sandbox-web-server`, which the stack runs, a clone's by these very names and a release's with the registry before them (STK-05), and `claude-agent`, in every spelling Docker takes for them. A plugin's image is called `claude-sandbox-<name>`, with a tag or without, which Docker takes for nothing else |

It builds an image from a `recipe` alone, since a `context` is a directory the *service* sees, the service key's among them, and removes none.

An image's labels are Docker's to say: how a recipe is read may change, and a base image brings its own. Six ways were found past a check that read the recipe as Docker's builder does. So the rule rests on the image that was built:

| Step | What the service does |
|---|---|
| the request | refuses what it can tell at once, with Docker asked nothing: a reserved name or label, a `context`, a reader of the recipe other than Docker's own (`# syntax=`, `BUILDKIT_SYNTAX`), a `LABEL` in the text that is reserved, has a name with a variable in it or is followed by `--` (`ONBUILD` too). A courtesy, not the boundary: it may let one through |
| the build | takes the turn over the image's name, in its memory, from before the build until the labels were looked at. Docker names an image as the build ends, before anyone can look. A container asked for by that name waits for the turn |
| the image | reads the labels it has, inherited ones included, and its names. With one of the sandbox's among them it removes the image and answers `refused`. The runtime port cannot take a name away, so each name is given to an empty image first, and that is removed |
| each container of a plugin's or the agent's | looks at its image first, by name or by ID, whoever built it, unless it is one of the sandbox's own images: so what a failed build or a killed service left starts nothing. `claude-sandbox.inputs` alone is no matter there, since no container is found by it |

- **What it costs.** A refused build takes the name from the image that had it before. A recipe cannot build on the agent's own image, whose labels it would inherit.
- **With a broker of before part 4.3b1** a refused image loses its name and stays on the disk until it is pruned by hand; a newer one removes an image without a name that it built for that user.

**The images it built for plugins, and their end** (SBX-63..SBX-66). The sandbox service keeps a record of each, `built-images`, by the image's ID: a name may lead to another image by tomorrow, and a label is inherited by whatever is built on the image.

| When | What the service does with the record |
|---|---|
| an image that a plugin or the agent asked for has passed the look at its labels (SBX-53) | writes it, still in its turn over the image's name: whose it is, the name, the run, and that it is the current one of the run's project or project group. The one that was so before under the same `claude-sandbox-<name>` no longer is |
| a run has a container of it | the same; a run that is answered it in `image.list` is noted alone |
| the old images were removed, as a session starts and as its container ends (INST-46, INST-137) | goes through the records, each in the turn over its image's names, and removes what is unused (SBX-64). Which projects and groups there still are it has from the driver, as for the old images; one that cannot be read counts as there |
| the image is gone | removes the record, last, so that a service killed in between tries again |

- **How it is removed.** The broker removes no named image but one that the sandbox's run built. So the service first takes the name away by the empty image, as for a refused one (above), and then removes the image without a name.
- **What stays.** An image without a record, one built before there were records among them, stays until it is removed by hand. A project that has not run since an update keeps its image until it runs again or is deleted; the user accepts that.
- **A known gap: a container that the service is not shown.** The runtime port shows it the user's own containers, by their owner's label, which one started by hand from such an image inherits. One whose label was overridden (`docker create --label claude-sandbox.owner= …`), or that is another uid's, uses the image unseen. Where nothing else keeps that image, the clean-up
  takes its name away under the container, and on Docker's containerd image store that can remove the image at once. The user decided to leave it so: the port does not say that an image is in use.
- **Not the clean-up's doing.** Where a plugin builds another image under a tag that an image already has, Docker's containerd image store drops the old image at once, even where a container uses it.

The services' containers are the user's too, so a plugin or the agent also reaches its own run's containers alone (SBX-43): the agent's container, `sandbox-<RUN_ID>`, and those tied to the
session, whichever plugin registered them. The sandbox service knows both by name and compares before it asks the port, so a container's ID in place of its name
finds nothing. A tie is to the container the service started, known by its ID, not to the name for good: once that container is gone, a later one of its name is not the run's. `register_container` with the name of a container that the plugin
did not register (a service's, say), there before or come just as Docker is asked for the new one, fails, reaches it at no moment and removes nothing (SBX-13). While a container is being started the record has, in place of the ID, a random label it is started with (`claude-sandbox.tied`), so that a
service that was killed meanwhile finds and removes its own half-started one, and never the one that had the name (SBX-48). Of any other container Docker is asked nothing that names it, not even an inspect. Any other is answered as one that is not there, since a refusal would say that it is. Among the others are the services'
containers, which hold the service key, and the run's container and its executor's: they hold the driver's token and the plugins'. So is a container started with `runtime("workload.run", …)`, which is tied to nothing:
one that is to be asked for later is started with `register_container`. Today's callers stay within it:

| Who | Asks | Of |
|---|---|---|
| what lists a run's changed files | `workload.exec` | its run's agent container |
| what starts a demo | `workload.inspect` | its run's agent container, until it runs; its demo, which it registered |
| what starts an editor's server | `workload.inspect`, `workload.log` | the container it registered: its address, and the line it prints once it listens; `not_found` it takes as ended |
| a plugin with a process of its own | `workload.inspect`, `workload.log` | that process's container, which it started with `start_process` |

**Containers tied to a session** (SBX-13..SBX-16, SBX-38, SBX-48): an editor's, a demo, a plugin's own process. A plugin registers one with
`register_container(spec)`, from a hook, from a page command or server of the run (SVC-67) or from a process of its own (lab/057), or starts a program of its own in one with `start_process`;
the service starts it, keeps its name with the run, and removes it when the session ends, or as it starts again where
the session ended meanwhile. A name is tied to one run at a time, whoever asks for it: of the agent's container under the lock over the names (INST-147), and of every
other (SBX-46). What is removed is asked for by its ID (SBX-48), the agent's container too. A program that lasts as long as its container (`vscode.py`) asks for it with
`runtime("workload.inspect", …)` until it has ended.

<a id="what-a-runs-containers-find"></a>
**What a run's containers find** beside [their plan](../../../interfaces/driver/spec/ARCHITECTURE.md#what-a-runs-containers-are-handed):

| Container | In `CLAUDE_SANDBOX_SERVICES` | At `/run/claude-sandbox`, a read-only secret | Else |
|---|---|---|---|
| the agent's | `credproxy`; `delegation` where the run orchestrates, by which its tools tell that they are there | `token`; `plugin-<name>` for each plugin's process that serves it: that one's secret, 64 hex digits (SBX-39). It is reached at `<name>`, the plugin's | `/run/credential-proxy/<set>/routes`, a line `<port> <route> <brief>` for each route: `credential_proxy_serve` hands it on with `pass_files` |
| one beside it that takes routes | `credproxy` | `token` | the same file for its own routes, by `sibling_pass("pass_files", …)`. A container that mounts one takes routes: the sandbox service knows it by that (SBX-36, NET-03) |
| a plugin's process | every service | `token`; `secret`, where it serves the agent | the files it names of the run's plan at their places in `/tmp/plan`, laid out as in the executor's container before its program starts; a file of USR-13 is put anew here too |
| an editor's, or another page server's | none | nothing | its server's secret, in its environment |
| one that a plugin's process reaches (`reached`) | none | nothing | what the plugin hands it in its environment; that process at an address of their network, where it takes no request without its secret (SEC-115) |

- **`run.start_process(name, command, files=[…], serves=port)`**: `command` is a list, its program a path in the plugin's own directory, as `api.server`'s; `files` names variables of the plan's `paths`. It answers the container's name, `claude-sandbox-plugin-<session>-<plugin>-<name>`, of which the plugin may ask
  `workload.inspect` and `workload.log` (SBX-43): so it learns that the process ended, with which status and last lines (LOG-25), and an exit hook can wait for it before it removes what the process still writes.
  - A plugin has one process that serves the agent at a time, since the agent knows it by the plugin's name and one secret. A name whose process still runs is a `conflict`, one whose process has ended is replaced (SBX-56). Once the run has closed the answer is `refused`, whatever there is of the name (SBX-16).
  - The run's agent may call it too: its container is named with the agent's name in the plugin's place, by which its own agent's container then reaches it.
  - A variable in `files` that leads to nothing in the plan adds nothing and fails nothing. A variable whose name the runtime port does not take, a shell's exported function (`BASH_FUNC_…`), is left out of the process's environment.
- **Its end.** The runtime port has no operation that ends a workload gently, and needs none: the sandbox service sends `{"signal": 15}` on a `workload.attach`, and removes the container once it has ended or after 30 s. The exit hooks start after 3 s at most (SBX-14, PLG-41). A hook that waits for its plugin's process, before it removes the entries that one still writes, has 27 s more at most, within the 60 s of SBX-05.
  The run's networks stay until the process is gone, also where the job went first (NET-07), and a resumed run's job waits for all of it (SBX-26). Until then the process may ask the sandbox service, which ends the run's connections only afterwards; every other service ends them 1 s after the run closed there (SVC-35).
- **A page server** gets `{"port", "secret"}` as its job's input and prints `{"host", "port"}` once a connection there is accepted: an editor's asks for its container with `served` and learns the address from `workload.inspect`, and that its program listens from the line that program prints. The service keeps the answer with the run, since the job
  outlives a restart of the service (JOB-08), and what the server prints in `page-logs/<plugin>` of the run's directory, which no container of a run has mounted. A server that cannot look at a header itself has the plugin's program before it in that container, which has the port, checks each request and passes it on on the container's loopback.
- **A demo** learns from `SANDBOX_DEMO_NAME`, `<RUN_ID>-<port>`, which its plugin sets in its container, that it is one. The plugin need not know where the web UI listens: the link is the web UI's to make.

## Feature mechanics

| Feature | Where |
|---|---|
| Demo lock per branch | the sandbox service's sessions, `sessions.demo_locks` |
