# Architecture of `src/services/credproxy`

How `src/services/credproxy` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## The credential proxy

```
 CREDPROXY (a container of the stack)                       CONTAINER (the agent's, or one beside it)
 credential_proxy_serve NAME ROUTES (+ the run's env)       credential_proxy_forward (before agent stages)
   └─ a route set per run; adds the credential, enforces       forward.py: a loopback port per route; each connection
      allowMethods / allowPaths; HTTP data plane                 there a tunnel (CPX-07), with the container's own key
        ▲  ◄──── the agent's network, or the container's own ────  agent sees containerEnv,
        │                                                          credentialEnv = "proxied-on-the-host"
        │ auth.credential: the entry as it is now, from the stack's executor (the worker watch)
        │ auth.provider (an agent's or plugin's code): a job per mint, its credential reused for the
        ▼ time its answer gives, until a login it names is another (CPX-03)
      provider job (the run's executor's) ── a refreshed login → the agent service keeps it (AGS-08)
```

A route set lives from its run's `serve` until `stop` or the run's close; its `${VAR}`s and proxy variables come
from the run's environment handed with `serve` (CPX-02). `auth.credential` the proxy takes as the credentials service keeps it
at each request, through [the worker `watch`](../../../interfaces/driver/spec/ARCHITECTURE.md#the-worker-watch) of the stack's executor (USR-04); only `auth.provider` is plugin or agent code, and runs as a job.
So a changed `auth.credential` goes with the very next request, since it is asked for with each, and a changed login within 2 s, since it is watched
(CPX-03): running the provider with each request would cost a job each time.

<a id="a-providers-authentication"></a>
**A provider's authentication.** A provider whose `options` name one (`credential`: an agent's token) is not handed what the credentials service keeps, and finding it in the run's plan would leave a
running run on the token of its start. So the proxy asks for the entry with each request, as for `auth.credential`, hands the job
what `get` answered on its standard input, where the provider's `core.credential` finds it, and reuses the job's answer only while the entry is the same.
A provider's `files` are `{"login:<agent>": version}`: the login that its answer was made from.

<a id="the-lock-of-a-refreshed-login"></a>
**The lock of a refreshed login.** The providers of several runs may find the same login lapsed at once. The agent service, which keeps it, lets one after the other at it (AGS-08, AGS-13):

```
 provider job (as agent:<name>@<run>)                    agent service
   │ the login lapses: login_lock ─────────────────────►   │ waits until no other has the lock, in the order they came
   │ ◄─ a stream: the login as it is under the lock ────   │
   │ refreshed meanwhile? then use that, and let go
   │ refresh it at the login's server
   │ ─ agent_login_put {login} ────────────────────────►   │ kept in place of the one before, in one step
   ▼ the stream ends, or the provider's job does ──────►   │ the lock goes with it
```

| Op, of the agent's own code alone, of a run or without one | Takes → answers |
|---|---|
| `agent_login` | nothing → `{"login": <its text, or null where there is none>, "version": <its version>}` |
| `login_lock`, a stream | nothing → the same, once the lock is had; no event follows, and the lock goes as the stream ends |
| `agent_login_put` | `login` → `{"version": <the new one's>}`; `refused` where the caller holds no lock by an open `login_lock` |
| `login_changes`, a stream, without a run alone | `names`: `["login:<agent>"]`, its own → its version, then each other one (USR-05) |

Whose login it is the service goes by the caller's identity, so no op takes a name or a path, and one agent's code never has another's. A sign-in puts its login under the same lock (USR-23). A login that nothing can refresh is replaced by another sign-in alone.

**Which authentications a run may use** (CPX-09). A route names an authentication, and the credential proxy puts its key on requests to an upstream the same route names; a provider's options name one too, which the job
is then handed. Both are the run's code's to say, so without a limit one run's plugins could spend, or read, every authentication the user has. The proxy therefore takes from a run the names in its plan alone (`user.entries`), at `serve`.
At `serve` too it refuses an upstream on the host's loopback (CPX-10), so that the run stops with the reason in place of answering its agent 502.

Nobody waits in a circle: a provider waits only for the lock, the service for no provider, and a provider that hangs is
killed after 30 s, its stream and so the lock going with it (CPX-04).

Route keys: `allowMethods`, `allowPaths`, `auth.credential` \| `auth.provider` + `auth.options`, `stream`, `brief` and `containers`.
