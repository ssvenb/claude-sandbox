# Kept runs

What becomes of a run once its last session is deleted ([kept-runs.smt2](kept-runs.smt2)).

```mermaid
stateDiagram-v2
  [*] --> Listed : the run is created (SBX-17)
  Listed --> Marked : its last session is deleted (SVC-54)
  Marked --> Listed : it is resumed (SVC-66)
  Marked --> Marked : the sweep finds an open item, a run that it started, or a view it cannot trust (SVC-58, SVC-59)
  Marked --> [*] : the sweep finds none of these (SVC-57, SVC-53)
```
