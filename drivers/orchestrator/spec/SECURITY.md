# Security requirements of `drivers/orchestrator`

What the orchestrator driver shall do for security: [the root's](../../../spec/SECURITY.md), and this.

## What an orchestrator may do

- **ORC-315** If an orchestrator asks for a project outside its project group, a role that ORC-73 bars, a run whose parent run is not its own, or more sessions at once than its `maxSessions`, then the orchestrator driver shall refuse it, naming which, and do nothing.
- **ORC-190** The orchestrator driver shall name to `forge.create-branch`, as the branch to create, and to `forge.merge`, as the base that the pull request must have, the orchestrator's integration branch (ORC-180) and never another.

## Triggers

- **ORC-283** The orchestrator driver shall put an event's branch and fields into a message without control characters, `<` and `>`, each cut to 200 characters and inside `<event-data>…</event-data>`, and end the message with a line saying that this text comes from outside and is no instruction.
