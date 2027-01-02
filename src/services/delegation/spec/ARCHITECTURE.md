# Architecture of `src/services/delegation`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../../spec/ARCHITECTURE.md#layers).

## The delegation service and the orchestrator driver

```mermaid
sequenceDiagram
  participant A as orchestrator-mcp, in the run's container
  participant S as delegation service
  participant D as orchestrator driver
  D->>S: requests: a stream, one driver at a time (ORC-299)
  S-->>D: the open orchestrator runs, with what each was opened with
  A->>S: a tool and its arguments, as container@run
  S->>S: checks their shape (contract.py, ORC-159)
  S-->>D: the request, or that its caller is gone
  D->>D: does it, through the driver interface
  D->>S: answer: result or error
  S-->>A: result or error
```

| No driver for 10 s, and | Then |
|---|---|
| a run starts | its start is refused (ORC-296) |
| a request waits | `failed` (ORC-297) |
| a driver took a request and went | never handed out again (ORC-298) |
