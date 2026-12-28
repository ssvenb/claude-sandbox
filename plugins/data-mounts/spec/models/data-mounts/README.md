# The data-mounts plugin's model

`data-mounts.smt2` models this plugin's requirements: the project's data directory in a run whose container starts.
Each transition is labelled with its condition and the requirements whose clauses give it. What the documentation says (DM-05) is not modelled.

```mermaid
stateDiagram-v2
    state "Container starts, the data directory at /data" as Up
    state "The agent reads /data" as Ro
    state "The agent writes /data, kept as the user's" as Rw

    [*] --> Up : the plugin is on (DM-01)
    Up --> Ro : readOnly (DM-02)
    Up --> Rw : otherwise (DM-03)
    Ro --> [*]
    Rw --> [*]
```
