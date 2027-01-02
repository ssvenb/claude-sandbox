# Architecture of `plugins/orchestrator`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

## The orchestrator's tools

Served only where the run has `ORCHESTRATES=1` (ORC-222, ORC-223):

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  agent["agent"] --> mcp["bin/orchestrator-mcp,<br/>in its container"]
  mcp --> svc["delegation service:<br/>passes it on"]
  svc --> drv["orchestrator driver:<br/>does it (ORC-295)"]
```
