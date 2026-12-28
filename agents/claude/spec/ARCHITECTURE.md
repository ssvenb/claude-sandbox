# Architecture of `agents/claude`

How `agents/claude` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## Feature mechanics

| Feature | Where |
|---|---|
| Claude retries a failed turn (AGT-67..73) | `agents/claude/chat.mjs` |
