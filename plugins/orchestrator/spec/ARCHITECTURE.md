# Architecture of `plugins/orchestrator`

How `plugins/orchestrator` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## Feature mechanics

| Feature | Where |
|---|---|
| Orchestrator tools | `plugins/orchestrator/bin/orchestrator-mcp` → `src/services/delegation` → `drivers/orchestrator`, which does what they ask (ORC-295); served only where the run has `ORCHESTRATES=1` (ORC-222, ORC-223) |
