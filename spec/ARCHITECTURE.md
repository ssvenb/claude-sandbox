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
    SV["<b>Services</b><br/>src/services/&lt;name&gt;<br/>one for each mechanism"]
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

**The design to come, not built yet**: one service for each mechanism. What there is today is in the [last table](#from-todays-services).

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  DRV["<b>Drivers</b>"]
  EXT["<b>Plugins and agents</b><br/>declare what a run gets"]

  subgraph SVC["Services, each in a container of its own"]
    direction LR
    SES["<b>Sessions</b><br/>runs and their<br/>conversations"]
    SID["<b>Sidecars</b><br/>containers beside<br/>the agent's"]
    ACT["<b>Actions</b><br/>operations<br/>on request"]
    TOK["<b>Tokens</b><br/>short-lived ones,<br/>minted outside"]
    PRX["<b>Proxy</b><br/>long-lived secrets,<br/>VPN hosts"]
  end

  DRV --> SES
  EXT --> SID & ACT & TOK & PRX

  classDef ext fill:#fde7c7,stroke:#b7791f,color:#1a202c
  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  class DRV,EXT ext
  class SES,SID,ACT,TOK,PRX core
```

| Service | A plugin or an agent declares | Who uses it |
|---|---|---|
| sessions | nothing: every run has one | drivers |
| sidecars | image, command, mounts (workspace, data), whom it serves (user, agent, another sidecar), when it starts, features | the user, the agent |
| actions | name, arguments, answer, the code that does it | the agent by MCP; drivers directly |
| tokens | type, the code that mints it, how long it lives | the agent's container, other plugins' code |
| proxy | routes: upstream, authentication, allowed methods and paths; VPN hosts and ports | the agent's container, sidecars |

### What a run sees

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  SES["<b>Sessions</b>"] -- "starts it, carries<br/>its conversation" --> AG["<b>Agent's container</b><br/>no long-lived credential"]
  TOK["<b>Tokens</b>"] -- "files in<br/>/run/credentials" --> AG
  AG -- "MCP" --> ACT["<b>Actions</b>"]
  AG -- "its network" --> CON["<b>Sidecar containers</b>"]
  AG -- "a local port<br/>for each route" --> PRX["<b>Proxy</b>"]
  AG -- "everything else,<br/>with a token or without" --> NET(("internet"))
  PRX --> UP(("upstreams that<br/>take a key"))
  PRX --> VPN["<b>VPN client</b><br/>one for each run"]
  VPN --> PRIV(("private<br/>networks"))

  classDef core fill:#dbeafe,stroke:#2b6cb0,color:#1a202c
  classDef run fill:#dcfce7,stroke:#2f855a,color:#1a202c
  classDef out fill:#ffffff,stroke:#718096,color:#1a202c
  class SES,TOK,ACT,PRX core
  class AG,CON,VPN run
  class NET,UP,PRIV out
```

### Token or proxy

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  Q{"can a short-lived,<br/>limited token be<br/>minted from it?"}
  Q -- "yes" --> T["<b>Tokens</b>:<br/>the agent holds the token"]
  Q -- "no" --> P["<b>Proxy</b>:<br/>the agent never holds the secret"]
```

<a id="from-todays-services"></a>
### From today's services

| Today | Becomes |
|---|---|
| sandbox | sessions; its containers beside the agent's: sidecars |
| delegation | actions |
| credentials | tokens |
| credential proxy | proxy |
| agent | open |
| plugin data | open |
| polling | open |
