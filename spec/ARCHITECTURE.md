# Architecture of claude-sandbox

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How a component is built: the `spec/ARCHITECTURE.md` beside it.

**This is the design to come, not built yet.** The components' documents describe what is built; what becomes of it is in the [last table](#from-todays-services).

## The whole

Three kinds of network:

| Network | Members |
|---|---|
| **trusted**, one | the gateway, the services, the job executors, the runs' containers |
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
  GW["<b>Gateway</b><br/>which cable?<br/>what does the<br/>policy say?"]
  subgraph TRUST["Trusted: one network"]
    SES["<b>Sessions</b><br/>runs, settings, policy"]
    ACT["<b>Actions</b>"]
    TOK["<b>Tokens</b><br/>keeps the secrets"]
    VIE["<b>Views</b>"]
    EX["<b>Job executors</b><br/>one for the stack, one for each run"]
    RC["<b>Runs' containers</b><br/>each holds a session"]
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
  class EX,RC run
  class OA,NG,WS,AG,SU,SA,VPN bad
  class WD,OR,SW,CLI ext
  class BR,HO,UP,DK,PN out
```

| | |
|---|---|
| Without a sign-in | there is no oauth-proxy, and nginx has the published port |
| The internet | the trusted network leads out; the agent's container, and a sidecar that asks for it, have an outbound network of their own, outside the policy |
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
  SC == "TCP" ==> SI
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

A solid arrow is "uses"; what has none is not allowed (SVC-68, with its one exception). A plugin and an agent may also use what their interface uses, and everything may use `src/common`, which uses nothing. Grey is the base of its layer.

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
| sidecar | sessions, which alone starts containers | image, command, mounts (workspace, data), whom it serves (user, agent, gateway, another sidecar), when it starts, features | as declared |
| action | actions | name, arguments, answer, who may call it, the code that does it | the agent by MCP; drivers directly |
| token | tokens | type, the code that mints it, how long it lives | the agent's container, other plugins' code |
| route | gateway | [its kind](#kinds-of-route), allowed methods and paths | the agent's container, sidecars |
| view | views | sources, events, entries it keeps | drivers |

### The gateway

The only way from a cable to anything else of the sandbox; what the policy does not allow is refused.

| Caller | Known by |
|---|---|
| a driver, a container that runs the agent's code, a sidecar for the gateway | the cable its connection arrives on, never its address |
| what the gateway passes on | the name that the gateway gives |
| a trusted container | the name that it gives |
| who uses the CLI | the broker's host socket, which the installation's user alone opens |

That a cable says who calls **rests on an experiment still to be made**; if it is refuted, each container with a cable keeps a key. Until then SEC-103 stands.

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
  POL -- "who may connect to what" --> GW["<b>Gateway</b>"]
  POL -- "which operation, action,<br/>token" --> SV["<b>Services</b>"]

  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  class POL,GW,SV core
```

| From | To | Allowed |
|---|---|---|
| the agent's container | actions | always; each action by its grant |
| | a route, a sidecar that serves the agent | by its grant |
| a sidecar with a cable | a route, another sidecar | as declared, by its grant |
| a driver | the operations and sidecars that its `driver.json` names | always, nothing else |
| a sidecar for the gateway | | nothing: the gateway connects to it |
| a container of a run | one of another run | never |

Within the trusted network nothing is checked but [which operation a caller may ask for](../src/services/interface/spec/ARCHITECTURE.md#callers-and-their-tokens).

### Jobs

No service runs a plugin's or an agent's code: it names a job, and a job executor connected to it runs it.

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  SES["<b>Sessions</b><br/>plans, settings,<br/>hooks"] --> RUN
  ACT["<b>Actions</b><br/>an action's code"] --> RUN
  TOK["<b>Tokens</b><br/>mints"] --> RUN
  GW["<b>Gateway</b><br/>a route's secret"] --> RUN
  VIE["<b>Views</b><br/>sources"] --> RUN
  RUN["<b>Job executor</b>"] --> ONE["<b>one for each run</b>:<br/>code for that run"]
  RUN --> ALL["<b>one for the stack</b>:<br/>plans, and what runs<br/>without a run"]

  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  classDef run fill:#dcfce7,stroke:#2f855a,color:#1a202c
  class SES,ACT,TOK,GW,VIE core
  class RUN,ONE,ALL run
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
| The plugin's or agent's code | a job that answers the secret, and refreshes it | a program in a sidecar that the connection passes through |
| Sees the traffic | the gateway alone | the program too |
| Carries | HTTP | HTTP, or TCP to a declared host and port |
| Lives | for one answer | for the session |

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
