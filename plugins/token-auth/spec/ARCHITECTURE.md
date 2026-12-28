# Architecture of `plugins/token-auth`

How `plugins/token-auth` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## Feature mechanics

| Feature | Where |
|---|---|
| token-auth kinds | `plugins/token-auth/<kind>/` (`mint.py`, container side) |
