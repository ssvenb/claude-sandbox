# Architecture of `src/services/interface`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../../spec/ARCHITECTURE.md#layers).

## The service interface

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  callers["callers: drivers, a run's process, jobs,<br/>plugins' processes, executors, holders, containers"] --> client["service client<br/>src/interfaces/service"]
  client -- "TLS 1.3 over TCP" --> server["server half, server/<br/>port · handshake · hello · ping<br/>ops, their args and callers · errors"]
  server --> runs["runs: open, held, closed"]
  server --> jobs["jobs, for the executors<br/>connected to it"]
  server --> ops["the service's own ops"]
```

```mermaid
sequenceDiagram
  participant C as caller
  participant S as service
  C->>S: handshake, its key made from its token (10 s, SEC-98, SEC-102)
  C->>S: hello
  S-->>C: {service, v, ops: each one's args, stream or tunnel, callers}
  C->>S: {"v":2, "op", "args"}
  alt an answer
    S-->>C: {"ok"} or {"error": {kind, message}}
  else a stream
    S-->>C: {"ok": snapshot}, {"event"}…, {"end": true}
  else a tunnel
    S-->>C: {"ok"}, then bytes both ways
  end
```

| Error kinds |
|---|
| `bad_request` · `unknown_op` · `refused` · `not_found` · `conflict` · `too_large` · `timeout` · `failed` |

### Finding a service

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  n["a service's name"] --> q{"in CLAUDE_SANDBOX_SERVICES?"}
  q -- "yes" --> a["that address: sandbox=sandbox:17810,…"]
  q -- "no" --> b["127.0.0.1 and its manifest's port"]
```

| Service | `port` | | Service | `port` |
|---|---|---|---|---|
| `sandbox` | 17810 | | `credproxy` | 17814 |
| `agent` | 17811 | | `delegation` | 17815 |
| `credentials` | 17812 | | `poll` | 17816 |
| `plugin-data` | 17813 | | | |

<a id="the-handshake"></a>
### The handshake

TLS 1.3 with an external pre-shared key and an ephemeral exchange (`psk_dhe_ke`), no certificate:

| | |
|---|---|
| the key's identity | the caller's: `driver`, `plugin:<name>@<run>`, … It crosses in the clear, and is no secret |
| the key | HMAC-SHA256, keyed with the 64 hex digits that end the identity's token (as text), of the service's name: its 32 raw bytes, not their hex digits. The service works it out from its service key; a client from its token. Another service's key is another key, so a connection passed on to the wrong service fails |
| both halves | TLS 1.3 alone. The client takes no certificate: it asks for one to be verified (`CERT_REQUIRED`) and trusts no authority. Without that, a server with any certificate and no key is accepted: tried, and it was sent the request |

### Runs

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  START(( ))
  Open(["<b>Open</b><br/>hold_run, a connection<br/>as long as the run"])
  Unheld(["<b>Unheld</b>"])
  Closed(["<b>Closed</b>"])
  END_(("gone"))
  START -- "open_run" --> Open
  Open -- "the last connection is<br/>gone, or the service<br/>restarted" --> Unheld
  Unheld -- "held again in time" --> Open
  Unheld -- "after 8 to 10 s<br/>(SVC-34), after a<br/>restart 30 s on the<br/>sandbox service and 90 s<br/>elsewhere (SVC-37)" --> Closed
  Open -- "close_run" --> Closed
  Closed -- "resumed" --> Open
  Closed -- "forget_run" --> END_
```

| Op | Takes → answers |
|---|---|
| `open_run` | `run`, `env`, and what the service needs of the run → `{dir, …}`; no process ID and no job command. Credentials: `credentials` (`[{owner, name, interval, timeout}]`), `providers` (`[{plugin, type, answers, gives}]`), and it answers `credentials`, the run's directory of them. Sandbox: `agent`, `plugins` (`[{name, sibling}]`), and `executor?`, the argv of the run's executor, which the driver interface names; without it the run gets no executor (tests) and no job; `session?`, the run's, by which the service knows its containers and the secrets with its plan ([left out by tests alone](../../../interfaces/driver/spec/ARCHITECTURE.md#a-run-without-a-session)). Credential proxy: `user?`, the plan's `user`: it asks for no entry but its `entries` (CPX-09). Delegation: `starter?`, the environment the run's sessions get |
| `hold_run` | `run` → a stream that holds the run open as long as the connection lasts (SVC-76); `not_found` where the run is not open (SVC-78). The sandbox service's events are the run's job's output, `{"out": <base64>}` and `{"err": <base64>}` (SBX-20) |
| `close_run` | `run`, `why?` (the run's start was abandoned, and why: logged once, LOG-18) → nothing |
| `forget_run` | `run` → nothing; the agent service's: a list of what failed, `<agent>: <why>` each (AGS-12) |

### The services' other ops

Those with no table of their own elsewhere:

| Service | Op, its callers | Takes → answers |
|---|---|---|
| credentials | `mint`, the driver | `run` → `{credentials: [the names minted], said: what the mints wrote to their standard error}`: each timed credential for the first time (CRED-06) |
| | `put`, `remove`, a run's plugin or agent | `name`, `data`; `name` → nothing (CRED-02, CRED-03) |
| | `token`, a plugin or agent with or without a run | `type`, `which?`, and without a run `project` → `{token, why}`, one of the two `null` (CRED-11) |
| | `has_token`, a run's plugin or agent | `type` → whether a provider would answer, minting nothing |
| plugin data, a plugin with or without a run | `put`, `append` | `scope` (`run` or `plugin`), `key`, `run?`, and `data` or `line` → nothing (DATA-02, DATA-03) |
| | `get`, `list`, `remove` | `scope`, `key`, `run?` → the data, a text, or `null`; `scope`, `prefix?`, `run?` → the keys, or `{<run>: [keys]}` for a plugin without a run that names none; as `get` → nothing |
| | `runs` | nothing → `{<run>: <whether it is open>}` (DATA-13) |
| credential proxy, a run's plugin or agent | `serve` | `name`, `routes`, `env` → `{sandbox?, siblings?}`: for each kind of container its routes, `[{name, port, brief}]` (CPX-01) |
| | `stop` | `name` → nothing |
| credential proxy, a run's agent container and one beside it | `tunnel`, a tunnel | `name` (the route set's), `route` → nothing, then the route's HTTP (CPX-07) |
| delegation | `delegation_serve`, a run's plugin or the driver | `run?`, `max_sessions?`, `roles?`, `close?` → nothing |
| | `requests`, the driver | a stream: `{runs: [{run, env, starter, max_sessions, roles}]}`, then `{open: <run>}`, `{close: <id>}`, `{request: {id, run, op, args}}` and `{gone: <id>}` (ORC-295) |
| | `answer`, the driver | `request`, `part`, `last?` → nothing: the answer as JSON text, in parts of a line each |
| | the orchestrators' tools, the run's container | the tool's arguments → the driver's answer |
| agent | `agent_auth_provide`, a run's plugin; `agent_auth_provided`, both | nothing → nothing; whether one did (AGS-01) |
| | `agent_home_handed`, the run's agent; `agent_home_spec`, a plugin | `entries`, texts → nothing; nothing → those entries |
| | `agent_home`, `agent_home_put`, `agent_home_remove`, `agent_home_prune`, the run's agent | nothing → the volume's name; `path`, `data`; `path`; `keep` → nothing (AGS-02..AGS-04) |

<a id="callers-and-their-tokens"></a>
### Callers and their tokens

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  key["service key, root's (SVC-29)"] -- "HMAC-SHA256<br/>of the identity" --> token["token: &lt;identity&gt;.&lt;hmac&gt;"]
  token -- "HMAC-SHA256<br/>of the service's name" --> psk["the connection's key"]
```

| Identity | Caller | Who | Gets its token |
|---|---|---|---|
| `driver` | `driver` | the driver interface, for every driver and a run's process | web, orchestrator and sweep: a secret of their containers, which root's program makes (SEC-99, SEC-124); run.sh: from the Docker broker, by `stack.token` (SEC-125); a run's process: from the sandbox service, a secret of its container (SEC-116) |
| `executor` | `stack-executor` | the stack's job executor, which alone is handed what the user has entered (SEC-147) | a secret of its container, which root's program makes |
| `executor@<run>` | `executor` | a run's job executor | from the sandbox service, a secret of its container |
| `holder@<session>` | `holder` | a session's holder | from the sandbox service, a secret of the run's container |
| `plugin:<n>@<run>`, `agent:<n>@<run>` | `plugin`, `agent` | their code for a run | from the service with the job; the executor hands it on in the environment, the run's job its several on a descriptor |
| `plugin:<n>`, `agent:<n>` | `poll` | their code without a run | the same |
| `container@<run>` | `container` | a run's agent container | from the sandbox service, a secret at `/run/claude-sandbox/token` (SBX-36) |
| `sibling@<run>` | `sibling` | a container beside it that takes routes | the same |

### What a caller sees

| The service | The caller gets |
|---|---|
| is not there | an error naming it, its address and where its state and diagnostics are, after 10 s (SVC-08) |
| goes before it answers | `failed`: the op may have been carried out; no second try (SVC-80) |
| takes too long | `timeout` (SVC-81) |
| goes under a hold, an executor, a holder or a driver's stream | connects again every second |
| is gone without a word | noticed within 10 s by a hold, an executor and a holder (SVC-79); never applied to a tunnel |
