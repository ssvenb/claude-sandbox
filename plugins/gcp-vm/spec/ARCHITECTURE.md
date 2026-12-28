# Architecture of `plugins/gcp-vm`

How `plugins/gcp-vm` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## Feature mechanics

| Feature | Where |
|---|---|
| gcp-vm broker | `plugins/gcp-vm/host/broker.py`, one per run, in a container of its own (`run.start_process`, SBX-38), stopped with SIGTERM when the run ends (VM-81), which the agent reaches at a port on its network with the secret of SBX-39; which other run has a broker, and whether its chip still counts, it and the source tell from `data.runs()` and the run's entry `broker.json`, which its exit hook removes, and which counts no more once the run is open no longer (VM-72, VM-83); its keys, known hosts and log in plugin data (ssh reads copies under `/tmp` of its container), the agent's key via `put_credential` / `remove_credential` |
