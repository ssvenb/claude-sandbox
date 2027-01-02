# Architecture of `src/services/plugin_data`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../../spec/ARCHITECTURE.md#layers).

## A plugin's web UI items

DATA-09:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  hook["the plugin's hook<br/>or process"] -- "data.put" --> svc["plugin data service:<br/>entries of the run"]
  svc -- "data.get" --> src["the plugin's source,<br/>in the polling service's job"]
  src --> view["the project's view"]
```
