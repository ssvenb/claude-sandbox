# Architecture of `src/services/plugin_data`

How `src/services/plugin_data` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## Feature mechanics

| Feature | Where |
|---|---|
| A plugin's web UI items | entries of the run in the plugin data service, read back by their sources (DATA-09) |
