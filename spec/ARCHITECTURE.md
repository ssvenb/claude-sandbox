# Architecture of claude-sandbox

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How a component is built: the `spec/ARCHITECTURE.md` beside it.

**This is the design to come, not built yet.** The components' documents describe what is built; what becomes of it is in the [last table](#from-todays-services).

## The whole

Three kinds of network:

| Network | Members |
|---|---|
| **trusted**, one | the gateway, the services, the job executor |
| **cable**, one for each driver, each container that runs the agent's code and each sidecar for the gateway | that container and the gateway |
| **static**, fixed in the compose file | two ends each: oauth-proxy and nginx, nginx and UI web server, nginx and web UI's driver; the gateway is on none |

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  BR["<b>Browser</b>"]
  subgraph OPEN["Open to the internet"]
    OA["<b>oauth-proxy</b>,<br/>if configured"]
    NG["<b>nginx</b><br/>splits by path<br/>and name"]
    WS["<b>UI web server</b><br/>static files alone"]
  end
  subgraph FOR["Faces another network, for each run"]
    VPN["<b>Sidecars for the gateway</b><br/>a VPN client"]
  end
  subgraph DRV["Drivers"]
    CLI["<b>CLI</b>"]
    SW["<b>Sweep</b>"]
    OR["<b>Orchestration</b>"]
    WD["<b>Web driver</b><br/>API, demos, editors"]
  end
  subgraph RUN["Untrusted: the agent's code, for each run"]
    AG["<b>Agent's container</b><br/>Sysbox, sudo, Docker inside"]
    SU["<b>Sidecars with the workspace</b><br/>demo, editor"]
    SA["<b>Sidecars of the agent's</b><br/>a virtual machine"]
  end
  GW["<b>Gateway</b>, Envoy<br/>which cable?<br/>what does the<br/>policy say?"]
  subgraph TRUST["Trusted: one network"]
    SES["<b>Sessions</b><br/>runs, settings, policy"]
    ACT["<b>Actions</b>"]
    TOK["<b>Tokens</b><br/>keeps the secrets"]
    VIE["<b>Views</b>"]
    EX["<b>Job executor</b><br/>the plugins' and agents' code"]
  end
  HO["<b>run.sh</b>,<br/>on the host"]
  PN(("private<br/>networks"))

  BR -- "published port" --> OA
  OA -- "static" --> NG
  NG -- "static" --> WS
  NG -- "static" --> WD
  SW -- "cable" --- GW
  OR -- "cable" --- GW
  WD -- "cable" --- GW
  AG -- "cable" --- GW
  SU -- "cable" --- GW
  SA -- "cable" --- GW
  GW --> SES
  GW --> ACT
  GW --> TOK
  GW --> VIE
  GW -- "secret routes" --> UP(("upstreams that<br/>take a key or login"))
  SES -- "the broker's socket,<br/>it alone" --> BK["<b>Docker broker</b><br/>root"]
  BK -- "starts each run's<br/>containers and cables" --> DK[("Docker")]
  HO -- "its terminal, by the<br/>broker's host socket" --> CLI
  CLI -- "cable" --- GW
  PN --- VPN
  VPN -- "cable" --- GW

  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  classDef run fill:#dcfce7,stroke:#2f855a,color:#1a202c
  classDef ext fill:#fde7c7,stroke:#b7791f,color:#1a202c
  classDef bad fill:#fee2e2,stroke:#c53030,color:#1a202c
  classDef out fill:#ffffff,stroke:#718096,color:#1a202c
  class GW,SES,ACT,TOK,VIE,BK core
  class EX run
  class OA,NG,WS,AG,SU,SA,VPN bad
  class WD,OR,SW,CLI ext
  class BR,HO,UP,DK,PN out
```

| | |
|---|---|
| Without a sign-in | there is no oauth-proxy, and nginx has the published port |
| The internet | by an outbound network of its own for each container that needs it (NET-16): the agent's, a sidecar that declares it, the gateway, the job executor; outside the policy |
| State | each service's in the stack's volume, by the storage port |

## Layers

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  subgraph EXT["Extensions: one folder each, adding one changes nothing below"]
    direction LR
    PLG["<b>Plugins</b> · plugins/&lt;name&gt;<br/>plugin.json · plugin.py<br/>what a run can do"]
    DRV["<b>Drivers</b> · drivers/&lt;name&gt;<br/>driver.json<br/>starts and shows runs"]
    AGT["<b>Agents</b> · agents/&lt;name&gt;<br/>agent.json · agent.py<br/>works in a run"]
  end

  subgraph L5["Layer 5"]
    DI["<b>Driver interface</b><br/>src/interfaces/driver<br/>settings, plans, runs, jobs"]
  end

  subgraph L4["Layer 4"]
    PI["<b>Plugin interface</b><br/>src/interfaces/plugin"]
    AI["<b>Agent interface</b><br/>src/interfaces/agent"]
    SC["<b>Service client</b><br/>src/interfaces/service"]
  end

  subgraph L3["Layer 3: a container each, none calls another"]
    SV["<b>Services</b><br/>src/services/&lt;name&gt;<br/>sessions · actions · tokens<br/>gateway · views"]
    SI["<b>Service interface</b><br/>src/services/interface"]
  end

  subgraph L2["Layer 2: src/orchestration"]
    RP["<b>Runtime port</b><br/>containers, networks, volumes, secrets, images"]
    SP["<b>Storage port</b><br/>records, logs, blobs"]
  end

  subgraph L1["Layer 1: the backends"]
    BR["<b>Docker broker</b> · src/broker<br/>root's, typed operations"]
    FB["<b>File backend</b> · src/storage"]
  end

  DK[("Docker")]
  VOL[("the stack's volume")]

  PLG --> PI
  DRV --> DI
  AGT --> AI
  DI --> PI & SC & AI
  PI & AI --> SC
  SC == "HTTP" ==> SI
  SI -. "base of" .-> SV
  SV --> RP & SP
  RP --> BR --> DK
  SP --> FB --> VOL

  classDef ext fill:#fde7c7,stroke:#b7791f,color:#1a202c
  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  classDef base fill:#e2e8f0,stroke:#4a5568,color:#1a202c
  classDef out fill:#ffffff,stroke:#718096,color:#1a202c
  class DRV,PLG,AGT ext
  class DI,PI,AI,SV,RP,SP,BR,FB core
  class SC,SI base
  class DK,VOL out
```

A solid arrow is "uses"; what has none is not allowed (SVC-68). A plugin and an agent may also use what their interface uses, and everything may use `src/common`, which uses nothing. Grey is the base of its layer; the gateway is a product of others and built on none.

## Mechanisms

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  EXT["<b>Plugins and agents</b><br/>declare what a run gets"]

  subgraph SVC["Services, each in a container of its own"]
    direction LR
    SES["<b>Sessions</b><br/>runs, conversations,<br/>settings · sidecars"]
    ACT["<b>Actions</b><br/>operations<br/>on request"]
    TOK["<b>Tokens</b><br/>keeps the secrets,<br/>mints short-lived ones"]
    PRX["<b>Gateway</b><br/>who may connect<br/>to what"]
    VIE["<b>Views</b><br/>what the user<br/>is shown"]
  end

  EXT --> SES & ACT & TOK & PRX & VIE

  classDef ext fill:#fde7c7,stroke:#b7791f,color:#1a202c
  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  class EXT ext
  class SES,ACT,TOK,PRX,VIE core
```

| Mechanism | Service | A plugin or an agent declares | Who uses it |
|---|---|---|---|
| session | sessions | [packages, commands, variables, briefing](#the-agents-container) | drivers |
| sidecar | sessions, which alone starts containers | image, command, mounts (workspace, data, its own), secrets, whom it serves (user, agent, gateway, another sidecar), when it starts, features | as declared |
| action | actions | name, arguments, answer, who may call it, the code that does it | the agent by MCP; drivers directly |
| token | tokens | type, the code that mints it, how long it lives, where it goes | the agent's container, a sidecar, a secret route, other plugins' code |
| route | gateway | [its kind](#kinds-of-route), allowed methods and paths | the agent's container, sidecars |
| view | views | sources, events, entries it keeps | drivers |

### The gateway

[Envoy](https://www.envoyproxy.io), with no code of the sandbox's. It is the only way from a cable to anything else of the sandbox; what the policy does not allow is refused.

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  SES["<b>Sessions</b>"] -- "the policy:<br/>who may reach what" --> F["<b>Files</b>, each replaced<br/>in one step"]
  TOK["<b>Tokens</b>"] -- "the secrets of<br/>secret routes" --> F
  F -- "within 2 s, open<br/>connections stay" --> GW["<b>Envoy</b>"]

  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  class SES,TOK,GW core
```

| Target | Reached on the cable as |
|---|---|
| a service | its name, each operation a path: `http://actions/…` |
| a sidecar | the name it declares; for a driver `<run ID>-<name>` |
| a secret route | `http://<route>.gateway` |
| a host behind a program route | its real name and port |

| Caller | Known by |
|---|---|
| whoever is on a cable | the cable that its connection comes in on |
| for a service, one of these | the name that the gateway puts into the request |
| the job executor | no name: it is trusted |
| who uses the CLI | the broker's host socket, which the installation's user alone opens |

That a cable says who calls, and that Envoy does all this so, **rests on experiments still to be made**. If the first is refuted, each container with a cable gets a key, and SEC-162 alone changes.

| The browser asks for | Way |
|---|---|
| the pages | oauth-proxy, if configured → nginx → UI web server |
| the API, called by the pages | oauth-proxy, if configured → nginx → web UI's driver → gateway → service |
| a demo, an editor | oauth-proxy, if configured → nginx → web UI's driver → gateway → sidecar |

### The policy

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  FIX["<b>Fixed rules</b>"] --> POL
  SET["<b>Settings</b>: project,<br/>group, role"] -- "as a run starts" --> GR["<b>Grants</b><br/>of the run"]
  DEC["<b>Declared</b> by its plugins<br/>and its agent"] --> GR
  GR --> POL["<b>Policy</b>,<br/>put together by sessions"]
  POL -- "who may reach what,<br/>by which operation" --> GW["<b>Gateway</b>"]
  POL -- "which actions,<br/>which tokens" --> SV["<b>Actions, tokens</b>"]

  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  class POL,GW,SV core
```

| From | To | Allowed |
|---|---|---|
| the agent's container | the actions of its grants | always |
| | a route, a sidecar that serves the agent | by its grant |
| a sidecar with a cable | a route, another sidecar | as declared, by its grant |
| a driver | the operations, actions and sidecars that its `driver.json` names | always, nothing else |
| a sidecar for the gateway | | nothing: the gateway connects to it |
| a container of a run | one of another run | never |

A run's grants are all that its plugins and its agent declare, less what its role's `deny` names. Within the trusted network nothing is checked.

### Jobs

No service runs a plugin's or an agent's code: it names a job, and the one job executor, which is connected to it, runs it as a process of its own.

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  SES["<b>Sessions</b><br/>plans, settings,<br/>start and end of a run"] --> RUN
  ACT["<b>Actions</b><br/>an action's code"] --> RUN
  TOK["<b>Tokens</b><br/>mints, renewed logins"] --> RUN
  VIE["<b>Views</b><br/>sources, events"] --> RUN
  RUN["<b>Job executor</b>"] --> ONE["<b>a process for each job</b>,<br/>handed what it needs on its<br/>standard input, and no more"]

  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  classDef run fill:#dcfce7,stroke:#2f855a,color:#1a202c
  class SES,ACT,TOK,VIE core
  class RUN,ONE run
```

### The agent's container

Each has Sysbox, `sudo` for every command and a Docker of its own. Plugins, the agent and the project's settings give the sessions service what goes into it:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  subgraph BUILD["Image build"]
    PK["<b>Packages</b><br/>names alone:<br/>apt, npm, …"] --> BC["<b>Build commands</b>"]
  end
  subgraph START["Start"]
    SC["<b>Start commands</b><br/>clone, project setup,<br/>dev server"] --> AG["<b>The agent</b>"]
  end
  BC --> SC

  classDef run fill:#dcfce7,stroke:#2f855a,color:#1a202c
  class PK,BC,SC,AG run
```

| | |
|---|---|
| A step that fails | stops the run; a start command that is declared so only warns |
| Variables, briefing | declared beside the commands |
| `/workspace`, the agent's home | a volume each, kept until the run is deleted for good |
| `/data`, where the project says so | one volume for all runs of the project |

### Token or route

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  Q{"can a short-lived,<br/>limited token be<br/>minted from it?"}
  Q -- "yes" --> T["<b>Token</b>:<br/>the agent holds it"]
  Q -- "no" --> P{"is adding a secret<br/>to each request<br/>enough?"}
  P -- "yes" --> S["<b>Secret route</b>"]
  P -- "no" --> R["<b>Program route</b>"]
```

### Kinds of route

| | Secret route | Program route |
|---|---|---|
| For | API keys, agents' logins | VPNs; upstreams whose requests are to be signed or rewritten |
| The plugin's or agent's code | a job of the tokens service that mints or renews the secret, or none | a program in a sidecar that the connection passes through |
| Sees the traffic | the gateway alone | the program too |
| Carries | HTTP | TCP to a declared host and port |

<a id="from-todays-services"></a>
### From today's services

| Today | Becomes |
|---|---|
| sandbox: sessions, runs' records, settings, containers beside the agent's | sessions |
| agent: home copies | sessions |
| agent: logins | tokens |
| credentials | tokens |
| credential proxy | gateway |
| delegation | actions |
| polling, plugin data | views |
| a run's container, a run's executor | nothing: the sessions service holds a session, the one job executor runs its jobs |
| plugins for permissions, certificates, data, setup and upstream keys | `sudo` for all, the host's certificates for all, and the settings `data`, `packages`, `buildCommands`, `startCommands`, `routes` |
