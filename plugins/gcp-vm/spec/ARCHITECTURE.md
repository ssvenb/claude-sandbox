# Architecture of `plugins/gcp-vm`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

## The VM broker

One for each run, `host/broker.py`:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  agent["agent's container:<br/>gcp"] -- "its network, with the<br/>secret of SBX-39" --> broker["VM broker, a container<br/>of its own (SBX-38)"]
  broker --> gce["Google Compute Engine:<br/>the run's VM"]
  broker -- "keys, known hosts, log,<br/>broker.json" --> data["plugin data service"]
  broker -- "the agent's key for the VM" --> cred["credentials service:<br/>/run/credentials"]
```

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  START(( ))
  Serving(["<b>Serving</b>"])
  Ending(["<b>Ending</b>"])
  END_(("gone"))
  START -- "the host hook starts it" --> Serving
  Serving -- "the run ends, SIGTERM<br/>(VM-81)" --> Ending
  Ending -- "the VM is deleted, the<br/>exit hook removes its<br/>entries" --> END_
```

| Entry | Says |
|---|---|
| `broker.json`, the run's | that the run has a broker; counts only while the run is open, by `data.runs()` (VM-72, VM-83) |
