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
    SV["<b>Services</b><br/>src/services/&lt;name&gt;<br/>sessions · actions · tokens<br/>proxy · views"]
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
    PRX["<b>Proxy</b><br/>routes to what<br/>takes a secret"]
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
| sidecar | sessions, which alone starts containers | image, command, mounts (workspace, data), whom it serves (user, agent, proxy, another sidecar), when it starts, features | as declared |
| action | actions | name, arguments, answer, who may call it, the code that does it | the agent by MCP; drivers directly |
| token | tokens | type, the code that mints it, how long it lives | the agent's container, other plugins' code |
| route | proxy | [its kind](#kinds-of-route), allowed methods and paths | the agent's container, sidecars |
| view | views | sources, events, entries it keeps | drivers |

### What a run sees

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  SES["<b>Sessions</b>"] -- "starts it, carries<br/>its conversation" --> AG["<b>Agent's container</b><br/>no long-lived secret"]
  TOK["<b>Tokens</b>"] -- "files in<br/>/run/credentials" --> AG
  AG -- "MCP" --> ACT["<b>Actions</b>"]
  AG -- "its network" --> CON["<b>Sidecars</b>"]
  AG -- "a local port<br/>for each route" --> PRX["<b>Proxy</b>"]
  AG -- "everything else,<br/>with a token or without" --> NET(("internet"))
  PRX -- "secret route" --> UP(("upstreams that<br/>take a key or login"))
  PRX -- "program route" --> PRG["<b>Sidecar that<br/>serves the proxy</b><br/>a VPN client, say"]
  PRG --> PRIV(("private<br/>networks"))

  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  classDef run fill:#dcfce7,stroke:#2f855a,color:#1a202c
  classDef out fill:#ffffff,stroke:#718096,color:#1a202c
  class SES,TOK,ACT,PRX core
  class AG,CON,PRG run
  class NET,UP,PRIV out
```

### Token or proxy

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
| Sees the traffic | the proxy alone | the program too |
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
| credential proxy | proxy |
| delegation | actions |
| polling, plugin data | views |
