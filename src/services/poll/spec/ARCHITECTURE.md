# Architecture of `src/services/poll`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../../spec/ARCHITECTURE.md#layers).

## The polling service

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  drv["drivers, through the driver interface's views"] -- "get · subscribe · want · refresh<br/>action · status · suggest · provided" --> svc["polling service<br/>a view for each project, in memory"]
  svc -- "jobs" --> exe["the stack's executor (JOB-01)"]
  exe --> short["a job each:<br/>catalog · action · status · suggest"]
  exe --> worker["a worker for each source<br/>with open wants"]
  short --> py["plugin.py, as plugin:&lt;name&gt;"]
  worker --> py
```

```mermaid
sequenceDiagram
  participant D as driver
  participant S as polling service
  participant W as source's worker
  D->>S: want
  S->>W: started, its calls one at a time
  loop every interval, the shortest of the open wants
    S->>W: call
    W-->>S: lists, items, notes
    opt the source has an events function and a previous result
      W->>W: fn(previous, current)
      W-->>S: events
    end
    S->>S: compose.py: by priority, then each map
    S-->>D: the view, and the declared events once
  end
  Note over S,W: a timeout kills that worker alone, a new catalog lets its running call finish
```

| Op | Takes → answers |
|---|---|
| `status` | `project`, `run_id`, `session`, `url`, `status`, `before` → nothing, once each status command has run (POLL-44) |
| `suggest` | `plugin`, `group`, `value` (the setting's value, a JSON text) → the JSON object the plugin's program prints (POLL-45) |

### Whether a project is there

| When | By |
|---|---|
| a request names a project the service does not poll (POLL-48) | [the worker `watch`](../../../interfaces/driver/spec/ARCHITECTURE.md#the-worker-watch): `{"look": "project:<name>"}`, once the name is a sound one. `null`: refused (POLL-25), and nothing else runs for the name. Without an executor for 10 s: `failed` (JOB-06) |
| the service polls the project (POLL-27) | the same worker's `{"changed": "project:<name>", "version": null}`; for the group's or this machine's settings that is a change like any other |
| a catalog is made meanwhile (POLL-27) | the job `catalog`, also as it fails: `null` for the project in its `files`. That is a project gone, not a catalog that failed (POLL-30) |
