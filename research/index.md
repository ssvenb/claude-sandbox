**Feasibility:** no assumptions

# Research wiki

How it is kept: [SCHEMA.md](SCHEMA.md). What was done, and when: [log.md](log.md). The assumptions
to prove, across all topics: [assumptions.md](assumptions.md).

| Topic | Question | Status |
|---|---|---|
| [docker-stack](docker-stack/index.md) | What would it take to run the whole host side in Docker containers, with only the Docker broker (layer 1) left on the host? | Analysis done (2026-12-20). Recommendation: one host-side container (option A′). Nothing in `spec/` is changed yet. Assumptions ASM-01..ASM-24, all `untested`. |
| [session-cards](session-cards/index.md) | How should the dashboard's session cards show much less text while meeting the requirements? | Analysis done (2026-12-20). Recommendation: option B (two lines, icon badges, hover/focus card). Would reword WEB-310 and VM-72. ASM-39 `not doable` as worded (no-JS `interestfor` only in Chromium); B stays feasible with a small JS hook that works in all three engines (lab/039-popover-hint). |
