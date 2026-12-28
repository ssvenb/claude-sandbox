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
        │ auth.credential: the entry as it is now, from the user's executor (user-files)
        │ auth.provider (an agent's or plugin's code): a job per mint, its credential reused for the
        ▼ time its answer gives, until a file it names changes (CPX-03)
      provider job (the run's executor's) ── a refreshed user login → the agent service has it written (AGS-08)
```

A route set lives from its run's `serve` until `stop` or the run's close; its `${VAR}`s and proxy variables come
from the run's environment handed with `serve` (CPX-02). `auth.credential` the proxy takes from the
authentication file as it is at each request, through the user's executor (USR-05); only `auth.provider` is plugin or agent code, and runs as a job.
So a changed `auth.credential` goes with the very next request, since it is asked for with each, and a changed login within 2 s, since its file is watched
(CPX-03): asking for the file with each request would take the login's lock each time.

<a id="a-providers-authentication"></a>
**A provider's authentication.** A provider whose `options` name one (`credential`: an agent's token) may not open the authentication file, and finding it in the run's plan would leave a
running run on the token of its start. So the proxy asks for the entry with each request, as for `auth.credential`, hands the job
what `get` answered on its standard input, where the provider's `core.credential` finds it, and reuses the job's answer only while the entry is the same.
A provider's `files` are `{path: version}`, or a list of paths, which it is then asked for once more as they are first watched.

<a id="the-lock-of-a-refreshed-login"></a>
**The lock of a refreshed login.** The provider asks for it, the user's executor takes it (AGS-08, AGS-13):

```
 provider job (as agent:<name>@<run>)          agent service                      user's executor: user-login
   │ the login lapses: login_lock {path} ────►  │ ──────────────────────────────►  │ flock on the file's directory, waiting for
   │ ◄─ a stream: the file, read under the lock │ ◄──────────────────────────────  │ whoever has it (the user's own CLI, too)
   │ refreshed meanwhile? then use that, and let go
   │ refresh it at the login's server
   │ ─ agent_login_put {path, key, value, entry?} ► ──────────────────────────────►  │ replaces the file, keeping its other keys
   ▼ the stream ends, or the provider's job does ─────────────────────────────────►  │ the lock goes with the job
```

| | Takes → answers |
|---|---|
| `login_lock`, a stream, the agent of a run's alone | `path` → `{"ok": {"file": <the file's text, or null where there is none>, "version": <its version>, "fixed"?: <why it is not to be written: a link, not the user's>}}` once the lock is had; no event follows, and the lock goes as the stream ends |
| `agent_login_put`, the agent of a run's alone | `path`, `key`, `value`, `entry?` → `{"ok": {"version": <the new file's>}}`; `refused` where the caller's identity holds no lock on `path` by an open `login_lock`; `failed` where the file is a link or no JSON object, which it leaves as it is, saying nothing of what it holds |
| the job `user-login`, on its output | `{"file": …, "version": …, "fixed"?: why it is not to be written}`, then for each write `{"ok": true, "version": <the new file's>}` or `{"error": why}` |
| the same, on its input (`say`) | `{"write": {key, value, entry?}}` |

A provider also reads its login so (a file beside it among them): it takes the lock, reads and lets go, since nothing in a run's executor may open the file (USR-01).
The paths of `user-login` and `user-tree` are the agent's code's to say. So both jobs refuse one that leads into the settings directory or the services' keys and state, and the agent service passes on
none but what the agent's manifest declares ([`userFiles`](../../../interfaces/agent/spec/ARCHITECTURE.md#user-files-of-an-agent)): once a run's code is in a container, any other path would be a way out of it.

**Which authentications a run may use** (CPX-09; part 4.3a). A route names an entry of the authentication file, and the credential proxy puts its key on requests to an upstream the same route names; a provider's options name one too, which the job
is then handed. Both are the run's code's to say, so without a limit one run's plugins could spend, or read, every authentication the user has. The proxy therefore takes from a run the names in its plan alone (`user.entries`), at `serve`.
At `serve` too it refuses an upstream on the host's loopback (CPX-10), so that the run stops with the reason in place of answering its agent 502.

Nobody waits in a circle: a provider waits only for the lock, the service and the executor for no provider, and a provider that hangs is
killed after 30 s, its stream and so the lock going with it (CPX-04).

Route keys: `allowMethods`, `allowPaths`, `auth.credential` \| `auth.provider` + `auth.options`, `stream`, `brief` and `containers`.
