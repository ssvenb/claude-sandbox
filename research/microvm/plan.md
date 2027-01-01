**Feasibility:** no assumptions

# Plan: microVMs for our sandboxes

Written 2027-01-01 on `claude-code/20270101-d47763` at `60cd60b1`, after reading our own side and while the sources were being fetched, before any finding was written.

**The user's questions.** "Could we also just use microVMs for our sandboxes? What would it make simpler?" And, added the same day: "They also run in openshell, would that be a better option for us?"

**What is meant.** claude-sandbox stays as it is: roles, orchestrator, web UI, credentials, plugins, drivers. Only the agent's container becomes a microVM, by an open-source runtime of our choice. Beside it stand OpenShell's own MicroVM driver, Docker Sandboxes, and staying on Sysbox.

**Decision it serves.** Whether to do anything about it, with which runtime, and in which order against the experiments already proposed. Nothing is decided. "It makes little simpler, stay on Sysbox" is as good a result as "do it".

**Why a topic of its own.** [alternatives](../alternatives/index.md) asks which products exist, [existing-projects](../existing-projects/index.md) whether one could replace our isolation and credentials. This asks about one part, the runtime under our own stack, which both left unread. What they say is linked, not repeated.

**Constraints.** KEEP IT SIMPLE. One rented machine, €30 a month, **not known whether it has `/dev/kvm`**. Roles, rights and orchestration stay as fine as today ([the user's answers](../alternatives/findings/08-users-answers.md)). The agent needs Docker and open internet.

**Criteria**, in this order:

1. How much of **our** code and requirements goes away, and how much comes.
2. Whether roles, rights and orchestration stay untouched.
3. Whether it fits under Docker as we use it: networks with names, volumes, `exec`, attached output, restarts of our services.
4. What it needs of the host.
5. How mature it is, and its record of security holes.

**Method.** Our specs and code first. Then each project's documentation, source and issue tracker of the day, at a named tag or commit. Nothing is run. Line counts of ours are counted; what would be added is an estimate and marked so.
