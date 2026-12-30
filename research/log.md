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

## [2026-12-20] ingest | compose-stack: the code, the spec and the prior research at e6cb91fc

Fetched the LLM Wiki gist again. Read README.md, spec/ARCHITECTURE.md, SECURITY.md (SVC-12, SVC-13,
SVC-29..33, POLL-23), the docker-stack pages and the lab/001..024 verdicts, src/broker/sandbox_api.py,
the service interface's server half and job runner, sessions.py and holder.py, the credproxy daemon,
drivers/web (main.py, proxy.py, domain/plugins.py), drivers/orchestrator, and every plugin that starts
a process or a container. Wrote compose-stack/plan.md first.

## [2026-12-20] ingest | compose-stack: Docker networking documentation and source

The bridge driver and port-publishing pages, the Engine 28 release notes, the dockerd reference, the
run reference (capabilities), the Compose networks reference, the Engine API version matrix, and moby's
ipamutils (default address pools). See compose-stack/sources.md.

## [2026-12-20] ingest | compose-stack: experiments N1–N5

Host reach to plain, internal and isolated internal networks; cross-network isolation; a NET_ADMIN
caller against a multi-homed service, with and without SO_BINDTODEVICE listeners; the default bridge;
ICC off (not run: no br_netfilter); network counts and timings. See compose-stack/experiments/n1-networks.md.

## [2026-12-20] query | compose-stack: recommendation and the verdict on "networks only"

Filed as compose-stack/index.md, design.md, options.md, affected-ids.md, migration.md and
decisions.md. Gave the twelve assumptions the design rests on the IDs ASM-25..ASM-36 (ASM-25..30
marked [NET]) in assumptions.md, all `untested`.

## [2026-12-20] lint | compose-stack

Checked the cross-links and anchors between compose-stack's pages and to docker-stack, a Feasibility
line on every page, and that every ASM row links its page. Noted on sources.md that ASM-01..24's rows
still read `untested` although lab/ holds their verdicts: no researcher task has relayed them yet
(ORC-263), so this research changes none of them.

## [2026-12-20] lint | compose-stack: review round 1

The reviewer found four claims contradicted by the code, the cited documentation or the design's own
table. Corrected: (1) agent, demo and VS Code containers sit on `egress`, a plain bridge the host
reaches ("all ports of containers on bridge networks are accessible from the Docker host",
port-publishing page), so keeping other users off their ports needs a root-owned firewall rule
(C6, ASM-38, D12), and `job-<R>` is on `egress` too; (2) the drivers run plugin and agent code
themselves (status commands, sign-in, `models`, `suggest`, `after_sign_in`, `forget_run`): added to
the inventory and moved to the `jobs` executor on a `runless` network (C5); (3) one driver network per
service instead of one shared, C3 reworded for servers that share a network, and the SVC-01 claim
narrowed; (4) the isolated mode is per address family: IPv6 off on every network (C1, ASM-37).

## [2026-12-20] ingest | session-cards

Read PR #497 (ce566bb3), the requirements, Linear, MDN (Popover, title) and Primer. Wrote session-cards/ with options A–E; recommended B. Added ASM-39.

## [2026-12-20] ingest | compose-stack: the PoC engineer's verdicts on ASM-25..ASM-38

Source: lab/025..038 (pull request #501). Set the fourteen rows of assumptions.md: `doable` ASM-26, 27,
30–33, 35, 36; `not doable` ASM-28 (a spoofed source in Y's subnet completes a connection on isolated
networks) and ASM-34 (a double-forked escapee outlives a job's timeout with today's `jobs.run` in a
job container); `inconclusive` ASM-25, 29, 37, 38 (stand-in hosts only). Feasibility: findings/02
`open`, 03 and 04 `not doable`, 05 and 06 `doable`. New page compose-stack/results.md (verdicts,
figures, the real-host runs). Folded in: C4 by ingress device alone with `rp_filter=1` and a
peer-subnet check; the executors' sweep (D13); `br_netfilter` checked and never
`DOCKER_IGNORE_BR_NETFILTER_ERROR`, or root's bridge tables (D10); Engine 27 fails closed (D14); the
broker's read-back; the web server's listener on `front`; the egress table's catch-all line; scale and
timing. Restated the verdict on "networks only" in index.md, options.md, findings/03 and
decisions.md: shown between containers, the host side resting on ASM-25, 29, 37, 38; T until they
are `doable`; the real-host runs as open step S1. Effort 45–68 → 48–71 days.

## [2026-12-20] lint | compose-stack: review round 1 of the verdicts' update

The reviewer found that four lines (results.md, index.md, findings/03 twice) said every
`inconclusive` assumption matched its hypothesis in the stand-ins. That holds for ASM-25, -37 and
-38, not for ASM-29: lab/029 had no `br_netfilter`, so ICC off with the module never ran; only root's
nftables alternative ran, in stand-ins. Corrected there and in options.md's confidence line.

## [2026-12-20] verdict | session-cards ASM-39

PR #503 (lab/039-popover-hint) refuted ASM-39 as worded: `interestfor` opens the hint popover without JS only in Chromium 161, not in Firefox 162 or WebKit 27.2. The `showPopover()` JS fallback passed in all three. Set ASM-39 to `not doable`; session-cards index, options and 02-patterns flagged `not doable` with a note that option B stays feasible with the JS hook.

## [2026-12-23] renumber | session-cards ASM-25 → ASM-39

PR #504 (compose-stack) uses ASM-25..ASM-38 and lab/025..lab/038 for other assumptions and experiments. The user kept both pull requests, so the session-cards assumption is now ASM-39 (was ASM-25) and its experiment lab/039-popover-hint (was lab/025-popover-hint), also in the entries above. A deliberate exception to "an ASM ID never changes": the old ID never reached the default branch for this assumption. Content, status and recommendation unchanged.

## [2026-12-23] lint | compose-stack: review of the merge with main

Main's lab verdicts of ASM-01..ASM-24 made two claims stale. sources.md now gives those rows'
statuses in assumptions.md instead of `untested`. A′'s effort is 22–33 days, not 20–31
(docker-stack/migration.md), in index.md, options.md and migration.md, so this design costs about
2.2× A′, not 2.3–2.5×; "less than half the work" still holds.

## [2026-12-27] ingest | google-auth

Read the code at dcf2c92b, the stage 6 plan at cae07c70, Google's documentation and google-auth 2.62.2; ran gcloud 596.0.2 without an
account. Wrote google-auth/ with six options; recommended the sandbox as its own identity provider in place of the planned renewers.
Added ASM-40..ASM-44.

## [2026-12-27] lint | google-auth: review round 1

Four findings, all taken. A service account key now comes before the sign-in where the provider cannot be registered, with a question on
key creation. Providers can be limited by custom constraints too. One subject for each authentication is recommended, with the trade-off
(one subject would let any run mint for every registered service account), so token-auth's and gcp-vm's loading changes. Claims without a source
were sourced, marked as inference or removed. ASM-40 also tests that another subject is refused.

## [2026-12-29] ingest | existing-projects

Read the specs at e11ef753, OpenShell v0.1.14 (documentation, source, issues, advisories) with its Docker driver, and nine other candidates, iron-proxy
among them, which was not in the task's leads. Nothing was run. Wrote existing-projects/ with four options; recommended keeping our architecture with an egress
proxy for each run, and an address of its own for VS Code. Added ASM-45..ASM-53.

## [2026-12-30] ingest | existing-projects: the four conflicts, with our side relaxed

Read OpenShell v0.1.14 (authorization, interceptors, drivers, upstream proxy, native TCP), its Docker driver at 94d6a576, ten of its issues, and the sources of Docker's
client, Sysbox, GitLab, Testcontainers, Docker Sandboxes, NetBird and ocproxy. Nothing was run. Wrote findings/06..09, rewrote options.md. Recommendation: still B, now with the
Docker sidecar and the VPN at the proxy, both worth doing without OpenShell. Added ASM-66..ASM-75 (ASM-54..ASM-65 are taken on other branches).

## [2026-12-30] lint | existing-projects

Two claims of the day before corrected. The gateway need not hold Docker's socket, since the stock driver runs apart (02, conflict 1). #4910 is a crashed gateway and #6945 a shared
supervisor, not any restart (01). ASM-45 and ASM-46 stay open but decide nothing any more.

## [2026-12-30] lint | existing-projects: review round 1

Three findings, all taken. OpenShell removes the proxy variables from the agent, it does not set them (07, ASM-73). #6945 also meets a killed gateway; what sets it apart
from #4910 is the shared supervisor (09, 01), which replaces what the entry above says of the two. Four claims without a source were sourced or marked as inference.

## [2026-12-30] query | existing-projects: the user's answers

Recorded the answers in findings/10, with the reading of the sixth marked as such. Open internet is a new hard conflict with OpenShell (#3856, checked in v0.1.14 and v0.1.15). Option B shrinks to the credential proxy
adding the GitHub token, with the agent's network open; `iron-proxy` for each run becomes the fallback. New page 11: trusted code shared by all runs. Rewrote options.md. Added ASM-76..ASM-79; ASM-70 now covers all
three agents, and page 07 names rule 45 (both non-blocking findings of the review of #581).

## [2026-12-30] lint | existing-projects: the user's answers, review round 1

One finding, taken. VIRT-08 is about the sandbox's Docker daemon, not KVM, so it moves to the sidecar and does not go (07, 10).

## [2026-12-30] query | existing-projects: towards a PoC of OpenShell

The user wants option A tried. New page 12 with the decisions, a proxy beside OpenShell's rules for open internet, and the VPN by policy. Corrected page 08: a changed driver is not needed, and plain HTTP probably takes the upstream
proxy in a Docker sandbox. Reworded ASM-47, -71, -72, -73, -75 and -79 (none on main), added ASM-82 (ASM-80 and ASM-81 are taken on another branch), and marked ASM-74 as deciding nothing.

## [2026-12-30] lint | existing-projects: towards a PoC, review round 1

One finding, taken. That one upstream proxy of the gateway holds the VPN is the lead's idea, not the user's decision, which is only that no VPN for each run is needed (08, 12, index).

## [2026-12-30] ingest | existing-projects: the PoC of OpenShell (lab/050 to lab/055)

Set ASM-71, -72, -73 and -82 to `doable`, ASM-47, -75 and -79 to `inconclusive`; page 06 is `doable`. Results on page 12, option A re-evaluated in options.md: possible, not yet to be chosen. Page 08's "plain HTTP goes directly" is refuted for a Docker
sandbox by lab/054. Added ASM-83 (both proxies in one gateway) and ASM-84 (a session's output and input).

## [2026-12-30] lint | existing-projects: after the PoC, review round 1

One finding, taken. options.md said both that only A serves the aim of maintaining less and that step 4 of B saves more code; the second was never measured. It now says what each option takes off us, as inference.

## [2026-12-30] ingest | existing-projects: the container layout

New page 13 with the layout that the user worked out with the lead: what is decided, what is proposed, where the diagram differs from lab/054 and OpenShell's documentation, and how the gateway would mint GitHub tokens. Added ASM-99 (ASM-85..ASM-98 are taken on other
branches). Took the three non-blocking findings of the review of #591 (options.md, index.md, page 04).

## [2026-12-30] ingest | existing-projects: plugins and agents under OpenShell

New page 14 with the lead's proposal, checked against our code and OpenShell v0.1.15; nothing of it is decided or tested. Page 13 names the VPN proxy as a single point of failure; options.md's first paragraph reordered (both from the review of #596).

## [2026-12-30] lint | existing-projects: plugins and agents, review round 1

One finding, taken. gcp-vm's broker puts credentials too (VM-73): an SSH key, for which no placeholder does, new for each VM. The call stays, and page 14 says what it needs.
