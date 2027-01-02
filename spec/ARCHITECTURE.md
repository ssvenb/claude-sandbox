# Architecture of claude-sandbox

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How a component is built: the `spec/ARCHITECTURE.md` beside it.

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
  SC == "TLS 1.3 over TCP" ==> SI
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

**The design to come, not built yet.** What there is today is in the [last table](#from-todays-services).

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
| session | sessions | nothing: every run has one | drivers |
| sidecar | sessions, which alone starts containers | image, command, mounts (workspace, data), whom it serves (user, agent, gateway, another sidecar), when it starts, features | as declared |
| action | actions | name, arguments, answer, who may call it, the code that does it | the agent by MCP; drivers directly |
| token | tokens | type, the code that mints it, how long it lives | the agent's container, other plugins' code |
| route | gateway | [its kind](#kinds-of-route), allowed methods and paths | the agent's container, sidecars |
| view | views | sources, events, entries it keeps | drivers |

### The gateway

Every connection between containers goes through it. A container of a run has one **cable**, an isolated network with two ends, itself and the gateway; what the policy does not allow is refused.

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  AG["<b>Agent's container</b>"] -- "cable" --> GW
  EX["<b>Run's executor</b>"] -- "cable" --> GW
  SC["<b>Sidecar</b>, calling"] -- "cable" --> GW
  WEB["<b>Drivers' containers</b>"] -- "cable" --> GW
  CLI["<b>run.sh</b>, on the host"] -- "published port,<br/>with a key" --> GW
  GW["<b>Gateway</b><br/>which cable?<br/>what does the policy say?"]
  GW -- "cable" --> SV["<b>Services</b>"]
  GW -- "cable" --> S2["<b>Sidecars</b>, serving"]
  GW -- "secret route" --> UP(("upstreams that<br/>take a key or login"))

  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  classDef run fill:#dcfce7,stroke:#2f855a,color:#1a202c
  classDef ext fill:#fde7c7,stroke:#b7791f,color:#1a202c
  classDef out fill:#ffffff,stroke:#718096,color:#1a202c
  class GW,SV core
  class AG,EX,SC,S2 run
  class WEB,CLI ext
  class UP out
```

| Beside the cables | |
|---|---|
| The agent's container, a sidecar that asks for it | an outbound network of its own: the internet is outside the policy |
| A minted token | a file in `/run/credentials`, from the tokens service |

### Who is calling

**Rests on an experiment still to be made**; if it is refuted, each container keeps a key. Until then SEC-103 stands.

| Caller | Known by |
|---|---|
| a container | the cable its connection arrives on, never its address |
| a plugin in a run's executor | the executor's cable, and the name that it gives |
| `run.sh` | its key |
| for a service, any of these | what the gateway says |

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
| a run's executor | the services | always; each operation by its caller |
| a sidecar | a route, another sidecar | as declared, by its grant |
| drivers | the services; sidecars that serve the user | always |
| any container of a run | a container of another run | never |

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
