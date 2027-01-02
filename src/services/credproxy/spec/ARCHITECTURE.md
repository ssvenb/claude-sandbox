# Architecture of `src/services/credproxy`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md). How the components stand together: [the root's](../../../../spec/ARCHITECTURE.md#layers).

## The credential proxy

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  agent["agent: a loopback port<br/>for each route"] --> fwd["forward.py,<br/>in its container"]
  fwd -- "tunnel (CPX-07)" --> proxy["credential proxy:<br/>checks the route,<br/>adds the credential"]
  proxy --> up["upstream"]
  proxy -- "auth.credential: the entry,<br/>at each request (USR-04)" --> exe["the stack's executor:<br/>worker watch"]
  proxy -- "auth.provider: a job<br/>for each mint (CPX-03)" --> job["the run's executor"]
```

| Route key | |
|---|---|
| `allowMethods`, `allowPaths` | what passes |
| `auth.credential` \| `auth.provider` + `auth.options` | where the credential comes from |
| `stream`, `brief`, `containers` | a streamed answer; what the agent is told; which containers get it |

| | |
|---|---|
| A route set lives | from `serve` until `stop` or the run's close (CPX-02) |
| Its `${VAR}`s and proxy variables | the run's environment, handed with `serve` |
| Refused at `serve` | an authentication not in the plan's `user.entries` (CPX-09); an upstream on the host's loopback (CPX-10) |
| A changed entry | goes with the next request |
| A changed login | within 2 s (CPX-03) |

<a id="a-providers-authentication"></a>
### A provider's authentication

```mermaid
sequenceDiagram
  participant P as credential proxy
  participant W as worker watch
  participant J as provider job
  P->>W: get, the entry that options.credential names
  W-->>P: the entry as it is now
  alt the entry is the same, and the answer's time is not up
    P->>P: reuses the last answer
  else
    P->>J: the entry, on its standard input
    J-->>P: credential, how long it may be reused, files: {"login:<agent>": version}
  end
```

<a id="the-lock-of-a-refreshed-login"></a>
### The lock of a refreshed login

AGS-08, AGS-13; a provider has 30 s (CPX-04):

```mermaid
sequenceDiagram
  participant J as provider job, agent:name@run
  participant A as agent service
  participant L as the login's server
  J->>A: login_lock
  A-->>J: the login as it is, once no other has the lock
  opt nobody refreshed it meanwhile
    J->>L: refresh
    J->>A: agent_login_put
  end
  J--xA: the stream ends, and the lock with it
```

| Op, of the agent's own code alone, of a run or without one | Takes → answers |
|---|---|
| `agent_login` | nothing → `{"login": <its text, or null where there is none>, "version": <its version>}` |
| `login_lock`, a stream | nothing → the same, once the lock is had; no event follows, and the lock goes as the stream ends |
| `agent_login_put` | `login` → `{"version": <the new one's>}`; `refused` where the caller holds no lock by an open `login_lock` |
| `login_changes`, a stream, without a run alone | `names`: `["login:<agent>"]`, its own → its version, then each other one (USR-05) |
