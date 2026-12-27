**Feasibility:** no assumptions

# Research wiki

How it is kept: [SCHEMA.md](SCHEMA.md). What was done, and when: [log.md](log.md). The assumptions
to prove, across all topics: [assumptions.md](assumptions.md).

| Topic | Question | Status |
|---|---|---|
| [docker-stack](docker-stack/index.md) | What would it take to run the whole host side in Docker containers, with only the Docker broker (layer 1) left on the host? | Analysis done (2026-12-20). Recommendation: one host-side container (option A′). Nothing in `spec/` is changed yet. Assumptions ASM-01..ASM-24, all `untested`. |
| [compose-stack](compose-stack/index.md) | How can the host side run as a Docker Compose stack with one container per service, following the user's design, and can Docker networks replace the services' sockets and caller tokens ("networks only")? | Analysis done (2026-12-20); the PoC verdicts on ASM-25..38 folded in (2026-12-20). Recommendation: the user's design if isolation is the goal; networks for reachability with tokens kept first (T), networks only (N) once ASM-25, -29, -37 and -38 pass on a real host (the user's open step). "Networks only" holds at container granularity under six conditions, now shown between containers, with services naming the caller by ingress device alone. Assumptions ASM-25..ASM-38: 8 `doable`, 2 `not doable` (ASM-28, ASM-34, absorbed by the design), 4 `inconclusive` (real host needed). |
| [session-cards](session-cards/index.md) | How should the dashboard's session cards show much less text while meeting the requirements? | Analysis done (2026-12-20). Recommendation: option B (two lines, icon badges, hover/focus card). Would reword WEB-310 and VM-72. ASM-39 `not doable` as worded (no-JS `interestfor` only in Chromium); B stays feasible with a small JS hook that works in all three engines (lab/039-popover-hint). |
| [google-auth](google-auth/index.md) | How should the sandbox authenticate to Google Cloud once nothing of it may run on, or read from, the host? | Analysis done (2026-12-27). Recommendation: the sandbox as its own identity provider (workload identity federation with an uploaded key set), with a subject for each authentication; where it cannot be registered, an uploaded service account key, and a sign-in only where keys are forbidden too; no renewers. Assumptions ASM-40..ASM-44, all `untested`. |
