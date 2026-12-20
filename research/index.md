**Feasibility:** no assumptions

# Research wiki

How it is kept: [SCHEMA.md](SCHEMA.md). What was done, and when: [log.md](log.md). The assumptions
to prove, across all topics: [assumptions.md](assumptions.md).

| Topic | Question | Status |
|---|---|---|
| [docker-stack](docker-stack/index.md) | What would it take to run the whole host side in Docker containers, with only the Docker broker (layer 1) left on the host? | Analysis done (2026-12-20). Recommendation: one host-side container (option A′). Nothing in `spec/` is changed yet. Assumptions ASM-01..ASM-24, all `untested`. |
