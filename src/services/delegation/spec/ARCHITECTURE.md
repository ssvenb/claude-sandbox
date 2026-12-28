# Architecture of `src/services/delegation`

How `src/services/delegation` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## Layers

### The delegation service and the orchestrator driver

```
 orchestrator run's container                          delegation service (L3)
   orchestrator-mcp ── over the agent's network ─────►   container@<run>, by its key; the tool and its
                    ◄── its result, or an error ──────   arguments' shape checked (contract.py, ORC-159)
                                                             │ requests: a stream for the driver alone:
                                                             │ the open orchestrator runs with what each was
                                                             ▼ opened with, then each request, or its caller gone
 orchestrator driver (drivers/orchestrator)  ── answer(request, result | error) ──► delegation service
   what a tool may reach and does: roles, projects, records, sessions, forge operations (the driver interface)
   events of the polling service → the sessions' triggers (ORC-270..ORC-276)
```

One orchestrator driver is connected at a time (ORC-299). Without one the service waits 10 s, then refuses the
run's start (ORC-296) or answers the request `failed` (ORC-297); a request a driver took and did not answer is never
handed out again (ORC-298).
