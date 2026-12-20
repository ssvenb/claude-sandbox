**Feasibility:** no assumptions

# Research wiki

How it is kept: [SCHEMA.md](SCHEMA.md). What was done, and when: [log.md](log.md). The assumptions
to prove, across all topics: [assumptions.md](assumptions.md).

| Topic | Question | Status |
|---|---|---|
| [docker-stack](docker-stack/index.md) | What would it take to run the whole host side in Docker containers, with only the Docker broker (layer 1) left on the host? | Analysis done (2026-12-20). Recommendation: one host-side container (option A′). Nothing in `spec/` is changed yet. Assumptions ASM-01..ASM-24, all `untested`. |
| [compose-stack](compose-stack/index.md) | How can the host side run as a Docker Compose stack with one container per service, following the user's design, and can Docker networks replace the services' sockets and caller tokens ("networks only")? | Analysis done (2026-12-20). Recommendation: the user's design if isolation is the goal; networks for reachability with tokens kept first (T), networks only (N) once ASM-25..30 hold. "Networks only" holds at container granularity under six conditions. Assumptions ASM-25..ASM-38, all `untested`. |
