# Architecture of `src/interfaces/agent`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md). How the components stand together: [the root's](../../../../spec/ARCHITECTURE.md#layers).

## The agent interface

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  home["host stage: agent.py on_home"] --> plug["the plugins' host stages"]
  plug --> start["host stage: agent.py on_start"]
  start --> init["container, node: agent-init.sh"]
  init --> pinit["the plugins' agent-init.sh"]
  pinit --> launch["launch.sh"]
  launch -- "terminal" --> prog["the agent's program"]
  launch -- "chat" --> chat["chat.mjs, speaking chat-wire.mjs"]
  chat --> prog2["the agent's program"]
```

| Path in `agents/<name>/` | Runs as | When |
|------|---------|------|
| `agent.json` | — | the manifest: `managedSettings`, `authTypes`, `git`, `settings`, `signIn`, `signedIn`, `signInCode`, `login` ([below](#an-agents-login)), `suggest`, `takes`, `models` |
| `agent.py` | you | in the run's executor's container, or without a run in the stack's: `register(api)` |
| `install.sh` | root | image build |
| `agent-init.sh`, `launch.sh` | `node` | container, before the plugins' agent stage / last |
| `chat.mjs` | `node` | the chat bridge, speaking `chat-wire.mjs` |
| `host/*.py` | you | the host helpers `agent.py` uses (`routes.py`, `credentials.py`) |
| `web/`'s `index.tsx` | browser | its part of the web UI |

### `agent.py` — `register(api)`

| Registration | Runs |
|---|---|
| `on_home` | in the run's host stage, before every plugin's host stage; handed `run` |
| `on_start` | in the run's host stage, after every plugin's host stage; handed `run` |
| `after_host_stages`, `on_exit` | as a `plugin.py`'s |
| `after_sign_in` | in the sign-in's job, for the agent service, after a sign-in on the dashboard (AGS-11) |
| `forget_run` | in a job for the agent service (AGS-12), once a run is deleted for good (at its last session's delete, or by the sweep for a kept run); handed its RUN_ID |

| `run`: a `plugin.py`'s, as `agent:<name>@<run>`, and | |
|---|---|
| `agent_auth_provided` | whether a plugin provides the login |
| `agent_login()` | what the kept login holds, or none |
| `agent_home()`, `agent_home_put(path, data)`, `agent_home_remove(path)`, `agent_home_prune(keep)` | the run's own home (AGS-02 to AGS-04) |

| The agent's credentials | |
|---|---|
| routes | `host/routes.py` |
| a provider, a job of the credential proxy | `host/credentials.py` |

<a id="an-agents-login"></a>
### An agent's login

AGS-08, AGS-13, AGT-92:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  signin["sign-in, in a container<br/>of the agent's image"] --> svc["agent service:<br/>one login for each agent, a text"]
  svc -- "run.agent_login()" --> py["agent.py"]
  svc -- "core.kept()" --> prov["credential provider"]
  prov -. "core.login(): refreshed,<br/>under its lock" .-> svc
```

[The sign-in](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in), [the lock](../../../services/credproxy/spec/ARCHITECTURE.md#the-lock-of-a-refreshed-login).

| Key of the manifest | Says |
|---|---|
| `signIn` | the command of the sign-in, run [in a container of the agent's image](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) |
| `login` | where that command leaves the login file, below the container's home: what is there once it ended with status 0 is kept |
| `signInCode` | `asked` (the default): the page behind the link ends on a code, which the user types in on the dashboard; `shown`: the command prints a code beside the link, which the user types in at that page |
| `signedIn` | the command that says whether the agent's program takes the login that is kept; without one, that there is a login counts |

### The agent service's ops for a driver

AGS-11, AGS-12:

| Op | Takes → answers |
|---|---|
| `signed_in` | `agent` → `true` or `false` |
| `sign_in` | `agent` → a stream: `{"building": <text>}` while [the agent's image](../../../services/sandbox/spec/ARCHITECTURE.md#an-agents-sign-in) is built for it, then `{"link": <text>}`, the link it prints, the last; of an agent that shows a code `{"link", "code"}` and, once the user has typed that in, last `{"signed_in": <what failed of the after-sign-in hooks>}` |
| `sign_in_code`, for an agent whose code is `asked` | `agent`, `code` → once signed in, what failed of the after-sign-in hooks, a text (empty: nothing) |
| `suggest` | `agent` → the JSON object it prints |
| `models` | `agent`, `group` → `{agent, models: [{id, name}]}`, or `{agent, error}` |
