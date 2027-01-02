# Architecture of `drivers/web`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

<a id="the-web-uis-container"></a>
## The web UI's containers

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  b["browser"]
  subgraph front["network front"]
    si["sign-in: oauth2-proxy,<br/>with --sign-in alone"]
  end
  subgraph webui["networks signed and web, isolated"]
    ws["web-server:<br/>nginx, the pages"]
    web["web:<br/>the web driver"]
  end
  svc["the services"]
  run["demos, plugins' page servers"]
  b -. "with --sign-in: 4180" .-> si
  si -. "signed" .-> ws
  b -- "without: 8787, with --bind<br/>also 17840 to 17871" --> ws
  ws -- "web: all but the pages" --> web
  web -- "services" --> svc
  web -- "R-demo, R-vscode" --> run
```

| Network | Kind | Members | Who else could pass a connection on | What that gains |
|---|---|---|---|---|
| `front`, with the published ports | outbound | `web-server`; with `--sign-in` the sign-in in its place | any local user; with `--bind` or a sign-in whoever reaches that address (SEC-130) | the web UI, as a browser has it: without a login but for the sign-in's |
| `signed`, with `--sign-in` alone | isolated | `sign-in`, `web-server` | nobody (SEC-133) | |
| `web` | isolated | `web-server`, `web` | nobody (SEC-127) | |
| a run's, of each container that is `served` | isolated | that container, `web` (NET-06) | | |

| Does | Which container |
|---|---|
| the pages, the content policy of `/page` (SEC-85), telling a demo's name by its form (SEC-112), 400 to an invalid path (WEB-340), 502 while the web driver is away (WEB-342) | `web-server` |
| the check of Host and Origin (WEB-242, SEC-75), the demos' relay by name and port (WEB-330, WEB-331), taking the sign-in's cookies out (WEB-22), a page server's secret (SEC-114) | `web` |
| the sign-in | `sign-in` |

| | |
|---|---|
| The demos' ports with `--bind` | 32, from 17840 to 17871, published from the start; `web-server` passes each on to the same port of `web` (WEB-331) |
| A demo's address | its container's name on the network it shares with `web` (WEB-249) |
| `web` listens on | the interface of the network `web` alone (`SO_BINDTODEVICE`) |
| Proxy variables of the sign-in | in its environment, from the environment file (STK-36): readable by root and the `docker` group |

<a id="a-name-that-nobody-has"></a>
### A name that nobody has

WEB-342, WEB-249, SEC-127: `web`, `web-server` and `sign-in` have `dns_opt: ["ndots:0"]`.

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  q["a container's name"] --> r{"Docker's resolver:<br/>is it there?"}
  r -- "yes" --> a["its address"]
  r -- "no, with ndots:0" --> n["no answer: 502"]
  r -- "no, without it" --> h["the host's name server,<br/>which may answer any name"]
```

<a id="the-web-servers-image"></a>
## The web server's image

`claude-sandbox-web-server` (STK-34, STK-39):

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  src["web/, the plugins' and<br/>agents' web/ (WEB-10)"] --> node["stage 1, Node:<br/>builds the pages"]
  certs["the host's certificates"] -. "mounted for the one step,<br/>in no layer (STK-16)" .-> node
  node -- "the pages" --> nginx["stage 2, nginx:<br/>pages and one configuration file"]
```

## The web driver

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  ws["web-server"] --> front["front.py<br/>guard · page servers · demos"]
  front --> api["api/<br/>HTTP, the events' WebSocket<br/>shapes in api/models.py"]
  api --> domain["domain/<br/>plain Python, shared state in state.py"]
  domain --> infra["infra/<br/>where the checkout and the pages are"]
  domain --> di["driver interface"]
  api -. "generates" .-> schema["web/src/api/schema.ts"]
```

| API, under `/api` | |
|---|---|
| Description | `/api/openapi.json`, `/api/docs` |
| Form | JSON in and out; an error is `{"error": …}` with 400, 404, 405, 409 or 500 |
| `state`, `projects`, `roles`, `groups`, `settings`, `auth` | what the dashboard shows and saves |
| `sessions` | with `messages`, `model`, `effort`, `questions`, `tasks`, `sides` and plugin `commands` |
| `sessions/…/events` | a WebSocket (WEB-346); close code 4404: no such session (WEB-349) |
| `agents/<name>/sign-in` | an agent's sign-in |
| `server` | the commit it runs, the commands that update it (WEB-335) |

| Started | Pages | Services |
|---|---|---|
| in its container | `web-server` has them | the stack's |
| by `serve.sh`, from a checkout | its own, of `web/dist` (WEB-343) | none of the stack's: its own by `CLAUDE_SANDBOX_SERVICES`, an environment file and a token in its home (INST-91, SEC-100) |
