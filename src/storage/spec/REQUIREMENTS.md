# Requirements of `src/storage`

What `src/storage` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Storage port

- **STO-12** The file backend shall keep each item at the place [ARCHITECTURE.md](../../orchestration/spec/ARCHITECTURE.md#what-each-service-keeps) gives for its collection, in the stack's volume (STK-21), so that a service started after an update of the stack reads the sessions with their conversations, the runs' records, the open runs and the plugins' data that the version before it kept there, with no migration.
