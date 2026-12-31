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

## [2026-12-30] ingest | kvm-broker

Issue #588: read the code and `spec/` at 3fe72bbc and the sources of Docker, containerd, runc, Sysbox, QEMU, KVM, Nova and cloud-init. Wrote kvm-broker/. Found
that `register_container` can already ask for `/dev/kvm`, so the VM goes into a container of its own and the Docker broker stays as it is. The user's added question, how the
agent names an image, has its own page (findings/04-image-choice.md). Nothing about KVM was run: this sandbox is the one #588 describes. Added ASM-85..ASM-93; ASM-45..ASM-84
are used on other branches of origin.

## [2026-12-30] lint | kvm-broker: review round 1

Two claims corrected against their sources. KubeVirt's pod runs as root with `NET_ADMIN`, so it is no precedent for opening `/dev/kvm` by group; QEMU's documentation, which names that way, is cited
instead. gcp-vm's broker does handle bytes of the VM (it relays SSH and reads its probe's output); what sets it apart from P is that it runs no guest and opens no image. The recommendation stands.

## [2026-12-30] verdict | kvm-broker ASM-85..ASM-93

PR #602 (lab/056 to lab/064, lab/kvm-host). `doable`: ASM-86, -87, -88, -90. `not doable`: ASM-91. `inconclusive`: ASM-85, -89, -92, -93. New page kvm-broker/lab-verdicts.md; 03-limit is flagged `not doable`, the
other pages with assumptions stay `open`. Changes to the plan: `MALLOC_ARENA_MAX=1` (new ASM-103, since it held in one run only), no qcow2 with snapshots, a streamed image's disk is enlarged. Recorded the user's
decisions on the image, Sysbox, nested KVM and the limit. Corrected 05-changes: SEC-107 does not cover the VM's container, so a new requirement is needed; E1 shows that such a container has `ip_forward` 1 and
cannot change it, so "no change to the Docker broker" holds for the device alone. ASM-94..ASM-102 are used on other branches of origin.

## [2026-12-31] query | kvm-broker: the commands' names, and the rerun with hardware KVM

The user decided: this broker's command is `kvm` with `ssh kvm`, and gcp-vm's becomes `gcp` with `ssh gcp` (05-changes, options). The PoC engineer reruns ASM-85, -86, -87, -89, -91 and -93 with hardware KVM, now that
the sandboxes have it. No status changed: they are those of #602, and the new verdicts follow. ASM-103, not yet merged, now asks for hardware KVM instead of a real host.

## [2026-12-31] lint | kvm-broker: review round 1 of #603

Two findings, both taken. The entry above and lab-verdicts.md gave the user a decision against a run on a bare host that they had not made; such a run is neither planned nor ruled out. `-cpu host,vmx=off` was cited to the kernel's
page on nesting; its form is in QEMU's documentation (qemu-cpu), and that it takes `/dev/kvm` from the guest is marked as an inference, not tried.

## [2026-12-31] verdict | kvm-broker: the rerun with KVM on a real CPU

PR #604 (lab/056 to 059, 061, 063 again; 073 and 074 new), in a VM with nested KVM on an Intel CPU, not on a bare host. `doable` now: ASM-85, -89, -93, and ASM-103. Unchanged: ASM-86 and -87 `doable`, ASM-91 `not doable`,
ASM-92 `inconclusive`. 01 and 04 are flagged `doable`; 02 stays `open` (ASM-92) and 03 `not doable` (ASM-91). The hangs and crashes did not come back in 97 VM starts. The time limits were met only with the kernel started directly, so
04-image-choice has a new section on booting. `vmx=off` is measured on Intel, no longer an inference. Corrected: the boot-loader failures were the lab's QEMU command, not the emulated CPU.

## [2026-12-31] lint | kvm-broker: review round 1 of #604

Two findings on research/, both taken; they correct the entry above. ASM-89 is `inconclusive`, not `doable`: the login after 25 s used a kernel put into the VM container's image beforehand, not the streamed file's; by its own
boot loader the image took 131 to 209 s against 120 in four settings, one layer deeper, and a bare host is unmeasured. 04-image-choice is `open` again. The QEMU that ended after 83 s of load in 073's control was put down to the memory limit; its cause was not
recorded. ASM-91 stays `not doable` on the two failed starts. Also taken in from the engineer's reruns: a VM that the limit ended after 177 s of load, and 103 VM starts in all, not 97.
