# Architecture of `src/interfaces/agent`

How `src/interfaces/agent` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## The agent interface

| Path in `agents/<name>/` | Runs as | When |
|------|---------|------|
| `agent.json` | — | the manifest: `managedSettings`, `authTypes`, `git`, `settings`, `signIn`, `signedIn`, `suggest`, `takes`, `models`, `userFiles` ([below](#user-files-of-an-agent)) |
| `agent.py` | you | in the run's executor's container, or without a run in the user's: `register(api)` |
| `install.sh` | root | image build |
| `agent-init.sh`, `launch.sh` | `node` | container, before the plugins' agent stage / last |
| `chat.mjs` | `node` | the chat bridge, speaking `chat-wire.mjs` |
| `host/*.py` | you | the host helpers `agent.py` uses (`routes.py`, `credentials.py`) |
| `web/`'s `index.tsx` | browser | its part of the web UI |

<a id="user-files-of-an-agent"></a>
**`userFiles`** (USR-17, AGS-14, AGS-15; part 4.3a): what an agent's code may have the user's executor copy, read or write for a run, each `{env?, default?, kind, writes?}`. They are too large for a plan, or change while
the run goes on, so they are named in it and never carried:

| Agent | Declares |
|---|---|
| with a login that is written back | `{"env": "AN_AGENT_HOME_DIR", "default": "~/.an-agent", "kind": "directory", "writes": ["login.json"]}`, `{"default": "~/.an-agent.json", "kind": "file"}` |
| that is read alone | `{"env": "AN_AGENT_HOME_DIR", "default": "~/.an-agent", "kind": "directory"}` |
| without a home of the user's | none |

The driver interface works out the paths as the run is planned (an entry without `writes` comes to `writes: []`: nothing in it may be written), and the run's process hands them to the agent service with `open_run`. The service compares names alone: a path is one of them, or lies below a directory of them as it is written, without `..`.
Where a link on the way leads is the user's own affair (a config directory kept in a dotfiles repository), but for the sandbox's own places, which the jobs still refuse to follow one into.
`writes` matters most: an agent's config directory holds hooks and settings that the user's own agent runs on the host, so whoever could write any file there could run anything there.

What the driver asks of an agent goes to the agent service, whose jobs run what the manifest declares (AGS-11, AGS-12). Its
ops of the driver alone, beside the runs' four:

| Op | Takes → answers |
|---|---|
| `signed_in` | `agent` → `true` or `false` |
| `sign_in` | `agent` → a stream: `{"building": <text>}` while [the agent's image](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) is built for it, last `{"link": <text>}`, the link it prints |
| `sign_in_code` | `agent`, `code` → once signed in, what failed of the after-sign-in hooks, a text (empty: nothing) |
| `suggest` | `agent` → the JSON object it prints |
| `models` | `agent`, `group` → `{agent, models: [{id, name}]}`, or `{agent, error}` |

## The plugin interface

### `agent.py` — `register(api)`

| Registration | Runs |
|---|---|
| `on_home` | in the run's host stage, before every plugin's host stage; handed `run` |
| `on_start` | in the run's host stage, after every plugin's host stage; handed `run` |
| `after_host_stages`, `on_exit` | as a `plugin.py`'s |
| `after_sign_in` | in the sign-in's job, for the agent service, after a sign-in on the dashboard (AGS-11) |
| `forget_run` | in a job for the agent service (AGS-12), once a run is deleted for good (at its last session's delete, or by the sweep for a kept run); handed its RUN_ID |

`run` is a `plugin.py`'s, as `agent:<name>@<run>`, plus `agent_auth_provided` and the agent service's home copy helpers `agent_home()`, `agent_home_copy(source, target, exclude)`, `agent_home_put(path, data)`, `agent_home_remove(path)` and `agent_home_prune(keep)` (AGS-02..AGS-04); an agent writes no file of the run's itself. `home.sh`, `host.sh`, `after-sign-in.sh` and `forget-run.sh` are refused.

## Feature mechanics

| Feature | Where |
|---|---|
| Chat bridge per agent, one event set | `agents/<name>/chat.mjs` → `chat-wire.mjs` |
| Agent home copies without credentials | an agent's `agent.py` (`on_home`: what to copy and keep out) → the agent service's copy ops (AGS-02..AGS-04) |
| Agent credential-proxy routes | `agents/<name>/host/routes.py`, `host/credentials.py` (a provider: a job of the credential proxy; a refreshed login written by the agent service) |
