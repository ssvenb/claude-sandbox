# Architecture of `drivers/orchestrator`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

## Event triggers

ORC-269 to ORC-276, ORC-283 to ORC-285:

```mermaid
sequenceDiagram
  participant P as polling service
  participant D as orchestrator driver
  participant S as sandbox service
  D->>S: watch every session
  D->>P: want and subscribe: each project with a live session whose role has triggers
  P-->>D: event {name, branch, fields}
  D->>D: the live sessions whose run's branch or target branch is the event's
  D->>S: prompt: the trigger's message, its fields filled in, once per trigger
  opt the session is an orchestrator's
    D->>D: its open wait_sessions ends with an empty list
  end
```

| Kept | Where |
|---|---|
| a session's triggers, as at its start | its run's record (ORC-270) |
| events sent | nowhere |

## Branches and merges

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  tool["an orchestrator's tool,<br/>or its run's start (ORC-236)"] --> drv["orchestrator driver"]
  drv -- "views.provided" --> poll["polling service"]
  poll -- "job" --> forge["the forge provider's action:<br/>forge.create-branch, forge.merge"]
```
