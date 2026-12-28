# Architecture of `drivers/orchestrator`

How `drivers/orchestrator` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## Feature mechanics

| Feature | Where |
|---|---|
| Event triggers (ORC-269..ORC-276) | `drivers/orchestrator`: the orchestrator driver watches every session of the sandbox service, wants and subscribes to each project with a live session whose role's `triggers` (taken at its start) are not empty, and sends each event's filled message (field values as tagged, cut, control-free data, ORC-283) to the live sessions one of whose branches is the event's (ORC-284: the branch its run's record works on, and the run's target branch the record keeps, SET-88, the default branch named by the project's view as last sent; never the branches of an orchestrator's sessions) through `held.prompt`, once per trigger, each time the polling service sends one, keeping no record of events sent; a message to an orchestrator's own session ends its open `wait_sessions` with an empty list (ORC-285); a session's triggers from its start are kept in its run's record, so that they hold across restarts (ORC-270); an ended session's is dropped and logged |
| Orchestrator's branches and merges | `drivers/orchestrator` → `views.provided` → the forge provider's action (its `api.provide`); the orchestrator's branch on the project it was started on is created at run start through the same route (`views.provided` → `forge.create-branch`, ORC-236) |
