# Architecture of `src/interfaces/agent`

How `src/interfaces/agent` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## The agent interface

| Path in `agents/<name>/` | Runs as | When |
|------|---------|------|
| `agent.json` | — | the manifest: `managedSettings`, `authTypes`, `git`, `settings`, `signIn`, `signedIn`, `signInCode`, `login` ([below](#an-agents-login)), `suggest`, `takes`, `models` |
| `agent.py` | you | in the run's executor's container, or without a run in the stack's: `register(api)` |
| `install.sh` | root | image build |
| `agent-init.sh`, `launch.sh` | `node` | container, before the plugins' agent stage / last |
| `chat.mjs` | `node` | the chat bridge, speaking `chat-wire.mjs` |
| `host/*.py` | you | the host helpers `agent.py` uses (`routes.py`, `credentials.py`) |
| `web/`'s `index.tsx` | browser | its part of the web UI |

<a id="an-agents-login"></a>
**An agent's login** (AGS-08, AGS-13, AGT-92). The agent service keeps one for each agent that has a sign-in, and nobody reads one in the user's home (USR-01):

| Key of the manifest | Says |
|---|---|
| `signIn` | the command of the sign-in, run [in a container of the agent's image](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) |
| `login` | where that command leaves the login file, below the container's home: what is there once it ended with status 0 is kept |
| `signInCode` | `asked` (the default): the page behind the link ends on a code, which the user types in on the dashboard; `shown`: the command prints a code beside the link, which the user types in at that page |
| `signedIn` | the command that says whether the agent's program takes the login that is kept; without one, that there is a login counts |

What the login holds the agent's own code alone knows: its `agent.py` asks for it (`run.agent_login()`), and its credential provider reads it (`core.kept()`) and, where it can be refreshed, does that [under its lock](../../../services/credproxy/spec/ARCHITECTURE.md#the-lock-of-a-refreshed-login) (`core.login()`). To every service it is a text.

What the driver asks of an agent goes to the agent service, whose jobs run what the manifest declares (AGS-11, AGS-12). Its
ops of the driver alone, beside the runs' four:

| Op | Takes → answers |
|---|---|
| `signed_in` | `agent` → `true` or `false` |
| `sign_in` | `agent` → a stream: `{"building": <text>}` while [the agent's image](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) is built for it, then `{"link": <text>}`, the link it prints, the last; of an agent that shows a code `{"link", "code"}` and, once the user has typed that in, last `{"signed_in": <what failed of the after-sign-in hooks>}` |
| `sign_in_code`, for an agent whose code is `asked` | `agent`, `code` → once signed in, what failed of the after-sign-in hooks, a text (empty: nothing) |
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

`run` is a `plugin.py`'s, as `agent:<name>@<run>`, plus `agent_auth_provided`, `agent_login()` (what the login that is kept holds, or none) and the agent service's home copy helpers `agent_home()`, `agent_home_put(path, data)`, `agent_home_remove(path)` and `agent_home_prune(keep)` (AGS-02..AGS-04); an agent writes no file of the run's itself. `home.sh`, `host.sh`, `after-sign-in.sh` and `forget-run.sh` are refused.

## Feature mechanics

| Feature | Where |
|---|---|
| Chat bridge per agent, one event set | `agents/<name>/chat.mjs` → `chat-wire.mjs` |
| The run's own agent home | an agent's `agent.py` (`on_home`: what it puts there, nothing of the user's home) → the agent service's home copy ops (AGS-02..AGS-04) |
| Agent credential-proxy routes | `agents/<name>/host/routes.py`, `host/credentials.py` (a provider: a job of the credential proxy; a refreshed login written by the agent service) |
