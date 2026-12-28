# Security requirements of `plugins/orchestrator`

What `plugins/orchestrator` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › orchestrator

- **ORC-56** The orchestrator's tools shall reach the host only through the delegation service, over the agent's network (NET-02) and with the key of `container@<run>`, which is the run's capability and which no container of another run has.
- **ORC-87** If what answers at the delegation service's address does not prove that it is the user's delegation service (SEC-98), then the orchestrator plugin shall stop the run with an error message before the run's container starts, having sent it neither a token nor anything of the run's environment.
