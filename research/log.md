**Feasibility:** no assumptions

# Log

Append-only. `grep "^## \[" log.md | tail -5` shows the last five entries.

## [2026-12-20] ingest | docker-stack: the code and the spec at 075e1c18

Read README.md, spec/ARCHITECTURE.md, the relevant parts of spec/REQUIREMENTS.md and
spec/SECURITY.md, src/broker/, src/services/interface/server/ (jobs.py, __init__.py, wire.py),
src/services/sandbox/host/sessions.py, install.sh, install-host.sh, the installer, the drivers'
manifests, drivers/web (main.py, serve-oauth.py, proxy.py, domain/system.py), drivers/cli, and the
host side of plugins vs-code, vpn, gcp-vm, dev-server and ca-certs. Wrote plan.md first.

## [2026-12-20] ingest | docker-stack: Docker, kernel and systemd documentation

Docker userns-remap, rootless mode and its troubleshooting page, host networking, the docker run
CLI reference, the compose container spec, unix(7), user_namespaces(7), systemd's container
interface, Sysbox's security guide, and GitHub release data for compose, moby, s6-overlay,
supervisor, sysbox and rootlesskit. See docker-stack/sources.md.

## [2026-12-20] ingest | docker-stack: experiments E1–E6

SO_PEERCRED across a bind-mounted socket, same-path mounts through the real broker (test mode),
loopback under host networking, the job runner without systemd, the hostname under host
networking, and a holder outliving its daemon in one container. See docker-stack/experiments/.

## [2026-12-20] query | docker-stack: recommendation

Filed as docker-stack/index.md (summary), options.md, migration.md, decisions.md and affected-ids.md.

## [2026-12-20] lint | docker-stack

The script files under experiments/ were moved into Markdown code blocks because
tests/unit/test_architecture.py (rule 32, INST-100) refuses host shell scripts anywhere in the
repository. Checked the cross-links between pages.

## [2026-12-20] lint | docker-stack: assumptions and feasibility

Main gained the rules for assumptions and feasibility (ORC-260..263, CI-23). Without redoing the
research, gave the 24 assumptions that the recommendation and the migration rest on the IDs
ASM-01..ASM-24, kept them in assumptions.md (all `untested`), listed them on their pages with the
E-experiment that already settles each where one does, and put a Feasibility line on every page.
SCHEMA.md now describes both conventions.

## [2026-12-20] ingest | docker-stack: lab verdicts of ASM-01..ASM-24

Ingested the PoC engineer's experiments `lab/001`..`lab/024` (pull request #495), without redoing
the research. assumptions.md: 22 rows `doable`, ASM-08 `inconclusive`, ASM-23 `not doable`, each
linking its experiment. Feasibility flags: findings 01, 03–07 and migration.md `doable`, findings 02
`open`, options.md `not doable` (ASM-23, option A's wording only). New page lab-verdicts.md; options,
findings 01, 06 and 07, migration (effort 22–33 days), decisions (D9–D11) and index updated.
Recommendation unchanged: A′ with S1.

## [2026-12-20] ingest | session-cards

Read PR #497 (ce566bb3), the requirements, Linear, MDN (Popover, title) and Primer. Wrote session-cards/ with options A–E; recommended B. Added ASM-39.

## [2026-12-20] verdict | session-cards ASM-39

PR #503 (lab/039-popover-hint) refuted ASM-39 as worded: `interestfor` opens the hint popover without JS only in Chromium 161, not in Firefox 162 or WebKit 27.2. The `showPopover()` JS fallback passed in all three. Set ASM-39 to `not doable`; session-cards index, options and 02-patterns flagged `not doable` with a note that option B stays feasible with the JS hook.

## [2026-12-23] renumber | session-cards ASM-25 → ASM-39

PR #504 (compose-stack) uses ASM-25..ASM-38 and lab/025..lab/038 for other assumptions and experiments. The user kept both pull requests, so the session-cards assumption is now ASM-39 (was ASM-25) and its experiment lab/039-popover-hint (was lab/025-popover-hint), also in the entries above. A deliberate exception to "an ASM ID never changes": the old ID never reached the default branch. Content, status and recommendation unchanged.
