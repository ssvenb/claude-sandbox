# Architecture of `src/services/interface`

How `src/services/interface` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## The service interface

```
 caller (the driver interface · a run's job · a mint or provider job · a polling job ·
         a process a plugin starts · a page command or server of a plugin · a job executor · a session's
         holder · a run's agent container · a container beside it)
   │  the service client (src/interfaces/service, layer 4: standard library only; on the host and in the
   │  images), each service's typed wrappers on the service interface's client half
   ▼  TLS 1.3 over TCP, its key made from the caller's token; inside it one JSON line a request
 {"v":2,"op":"put","args":{"name":"vm-key","data":"…"}}
   → {"ok":…}  |  {"error":{"kind":"refused","message":"plugin:some-plugin@<run> may not call forget_run"}}
   stream:  {"ok":<snapshot>}  {"event":…}…  {"end":true}            tunnel:  {"ok":…}, then bytes both ways
   ▼
 server half (src/services/interface/server, layer 3): every service daemon is built on it
   ├─ its port, on its container's networks · the handshake · hello · ping · ops typed, args validated before the op runs
   ├─ errors: bad_request · unknown_op · refused · not_found · conflict · too_large · timeout · failed
   ├─ callers: the identity whose key the connection was made with (HMAC under the user's service key), whatever
   │  network it comes over; each op declares its callers, a refusal names caller and op
   ├─ runs: open_run (id, environment, what the service needs) · hold_run (a stream) · close_run · forget_run;
   │  a run's state goes when it closes or no connection has held it for 8 to 10 s; taken back on restart, where one
   │  holds it again within 30 s
   ├─ its state: a namespace of the storage port, its open runs' records among it (SVC-37) · what a run's
   │  containers get from it: secrets and volumes of the runtime port
   └─ jobs: a service hands each to the executor connected to it (a stream op of the executor's), and gets back what
      it printed and how it ended; it starts no plugin or agent code itself
```

**Finding a service.** The entry for its name in `CLAUDE_SANDBOX_SERVICES` (`sandbox=127.0.0.1:17810,poll=…`), else `127.0.0.1` and
its manifest's `port`. There is no discovery service: the names are few and fixed. On the host the default is right for run.sh, since the
sandbox service's port is published there, and no other service's is; in a container the sandbox sets the variable to the services' names
(`sandbox=sandbox:17810,…`), which Docker's DNS answers on each of the container's networks. The variable is for callers alone: a daemon listens at its
manifest's port on every address of its own container, since a name leads to one network of it (SVC-12, SVC-71). run.sh takes the variable from its shell (INST-92).

| Service | `port` | | Service | `port` |
|---|---|---|---|---|
| `sandbox` | 17810 | | `credproxy` | 17814 |
| `agent` | 17811 | | `delegation` | 17815 |
| `credentials` | 17812 | | `poll` | 17816 |
| `plugin-data` | 17813 | | | |

This name is `name` in the service's `service.json` (SVC-02); what is called after the service is made from it: its key in the compose file and `claude-sandbox-<name>` in
the journal (STK-11).

**A connection** begins with the handshake, then `hello`. The answer is `{service, v, ops}`: `ops` gives each op's `args`
(each with its `type` and whether it is `required`), whether it is a `stream` or a `tunnel`, and its `callers`. The polling service's
`hello` takes `settings_dir?` and `projects_dir?` too (POLL-22). One that has not done its handshake 10 s after it was opened is
ended, by either side, however it spends them (SEC-98, SEC-102); one that has is never ended for being idle.

<a id="the-handshake"></a>
**The handshake.** TLS 1.3 with an external pre-shared key and an ephemeral key exchange (`psk_dhe_ke`), which Python's `ssl` has
from 3.13 on (`set_psk_client_callback`, `set_psk_server_callback`), so there is no certificate, no file and no dependency:

| | |
|---|---|
| the key's identity | the caller's: `driver`, `plugin:<name>@<run>`, … It crosses in the clear, and is no secret |
| the key | HMAC-SHA256, keyed with the 64 hex digits that end the identity's token (as text), of the service's name: its 32 raw bytes, not their hex digits. The service works it out from its service key; a client from its token. Another service's key is another key, so a connection passed on to the wrong service fails |
| both halves | TLS 1.3 alone. The client takes no certificate: it asks for one to be verified (`CERT_REQUIRED`) and trusts no authority. Without that, a server with any certificate and no key is accepted: tried, and it was sent the request |

A request is `{"v":2,"op","args"}` and nothing else: a `token` in it is a field like any other the wire does not have, and is refused
as `bad_request` (SVC-19). A run's containers call as everyone does, with the handshake: no
service has a unix socket (SVC-12), and what a container sends to a route goes through a tunnel (SVC-87).

It replaces stage 3's `proof` over a nonce, which could be passed on: whoever took a service's port while the service restarted handed a
client's `hello` to the real one, its proof back, and was sent the token. Two smaller changes were weighed. Binding the proof to
the connection's addresses stops that relay, but the token still crosses: on a bridge network, a container beside the client with no
more than Docker's default capabilities drew the traffic to itself and read the token of each connection. It also fails where an address is
translated: the services' published ports show a daemon the network's gateway in place of the client, and so would
another runtime's service address. Signing each request instead of sending the token keeps the token, but leaves the
requests readable, and `open_run` carries the run's secrets.

**Runs.** Every service has these four ops, the driver's alone (the polling service keeps no run, so the driver opens none on it):

| Op | Takes → answers |
|---|---|
| `open_run` | `run`, `env`, and what the service needs of the run → `{dir, …}`; no process ID and no job command. Credentials: `credentials` (`[{owner, name, interval, timeout}]`), `providers` (`[{plugin, type, answers, gives}]`), and it answers `credentials`, the run's directory of them. Sandbox: `agent`, `plugins` (`[{name, sibling}]`), and `executor?`, the argv of the run's executor, which the driver interface names; without it the run gets no executor (tests) and no job; `session?`, the run's, by which the service knows its containers and the secrets with its plan ([left out by tests alone](../../../interfaces/driver/spec/ARCHITECTURE.md#a-run-without-a-session)). Credential proxy: `user?`, the plan's `user`, by which it asks for entries, and for none but `entries` (CPX-09). Agent service: `agent_files?` (USR-17). Delegation: `starter?`, the environment the run's sessions get |
| `hold_run` | `run` → a stream that holds the run open as long as the connection lasts (SVC-76); `not_found` where the run is not open (SVC-78). The sandbox service's events are the run's job's output, `{"out": <base64>}` and `{"err": <base64>}` (SBX-20) |
| `close_run` | `run`, `why?` (the run's start was abandoned, and why: logged once, LOG-18) → nothing |
| `forget_run` | `run` → nothing; the agent service's: a list of what failed, `<agent>: <why>` each (AGS-12) |

The other ops of the services that have no table of their own here:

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
| | `agent_home`, `agent_home_copy`, `agent_home_put`, `agent_home_remove`, `agent_home_prune`, the run's agent | nothing → the volume's name; `source`, `target`, `exclude?`; `path`, `data`; `path`; `keep` → nothing (AGS-02..AGS-04). A `target` of `.` is the copy itself: each name in the source replaces that name, and the others stay |

<a id="callers-and-their-tokens"></a>
**Callers and their tokens.** A token is the caller's identity, a `.`, and the HMAC-SHA256 of the identity under the user's
service key, which root's program makes and keeps ([the stack's secrets](../../../../spec/ARCHITECTURE.md#the-stacks-secrets), SVC-29).

An op declares its callers by the names in the second column; `poll` is any plugin's or agent's code without a run, a polling
job or not.

| Identity | Caller | Who | Gets its token |
|---|---|---|---|
| `driver` | `driver` | the driver interface, for every driver and a run's process | web, orchestrator and sweep: a secret of their containers, which root's program makes (SEC-99, SEC-124); run.sh: from the Docker broker, by `stack.token` (SEC-125); a run's process: from the sandbox service, a secret of its container (SEC-116) |
| `executor`, `executor@<run>` | `executor` | the user's and a run's job executor | the user's: a secret of its container, which root's program makes; a run's: from the sandbox service, a secret of its container |
| `holder@<session>` | `holder` | a session's holder | from the sandbox service, a secret of the run's container |
| `plugin:<n>@<run>`, `agent:<n>@<run>` | `plugin`, `agent` | their code for a run | from the service with the job; the executor hands it on in the environment, the run's job its several on a descriptor |
| `plugin:<n>`, `agent:<n>` | `poll` | their code without a run | the same |
| `container@<run>` | `container` | a run's agent container | from the sandbox service, a secret at `/run/claude-sandbox/token` (SBX-36) |
| `sibling@<run>` | `sibling` | a container beside it that takes routes | the same |

**What a caller sees.** A service that is not there: tried for 10 s, then an error naming it, its address and where its state and diagnostics are
(SVC-08). One that goes before it answers: the kind `failed`, saying the op may have been carried out, and no second try
(SVC-80). One that takes too long: `timeout` (SVC-81). What lasts (a run's hold, an executor, a holder, a driver's
stream) connects again every second. That the other end is gone without a word must be
noticed within 10 s on three kinds of connection: a run's hold, an executor's and a holder's (SVC-79). A tunnel must not go by that: its client may leave what it is sent unread for as long as it likes. One setting (`TCP_USER_TIMEOUT`) for every
connection once cut a tunnel whose client had paused, so a connection that becomes a tunnel gives it up; keepalive stays on.

The wire is language-neutral (JSON values alone, ops described by `hello`), so a service or a client may be
written in another language without changing its callers.
