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

## [2026-12-30] ingest | compose-update

Read the stack's and the broker's code and spec at 3fe72bbc, Compose's documentation, source and releases, and OpenShell's deployment files at v0.1.15; ran eight small experiments on Engine 29.10.2 with
Compose 5.8.1. Wrote compose-update/ with three levels; recommended the images and the compose file from the registry, without the stack's unit, the broker unchanged. A later move to OpenShell weighed apart, from pull request #573, which is not merged.
Added ASM-54..ASM-64; ASM-45..ASM-53 are that pull request's.

## [2026-12-30] lint | compose-update: review round 1

Two findings, both right. Today the registry alone decides nothing (digests from the release), so level 1 costs security too: its writer gets the sandbox's secrets. The options, the level 3 page and the question to the user say so now, with digests in two steps as the way that keeps today's safety.
And a container can replace a place that another mounts: the home copies lie inside the agent service's directory. E9 shows it and that a place beside it repairs it; the migration then moves that directory. Added ASM-65, reworded ASM-54.

## [2026-12-30] verdict | compose-update ASM-54..ASM-60, ASM-65

Pull request #583 (lab/040 to 049, lab/level2). `doable`: ASM-54, 55, 56, 58, 59, 60, 65. `inconclusive`: ASM-57, untested for CI and ghcr.io. ASM-61 to 64 stay `untested`. Pages options, 01 and 03 are now `doable`; 02 stays `open` by ASM-57.
Without an ID: no unit of ours but the broker's two (lab/043, confirmed); Compose 5.8.1 for `up --wait` (lab/049, refuted), so 5.7.1 stays the least.
Corrected: the rendering stays on the host for a clone and does not move to CI; an update without the late address leaves 8 containers down; no snapshot and no preparing container needed; the migration page rewritten from lab/043.
**The recommendation changed**, for the user to decide: mounts from disk with nothing published (about -150 lines) before level 2 (about -80), by the user's aim of a simpler project. Its price: no single command for an update. Open: publishing, the late address, STK-17 and SEC-121.

## [2026-12-30] query | compose-update: the user's decisions, and a loop in the web server's image

The user decided: mounts from disk, moving image tags, nothing published; STK-17's message and SEC-121's removal dropped; neither the sysctl nor the broker's loop for a late address. Recorded in decisions.md, with what of lab/040 to 049 carries over (tags were not run). Options, index and affected-ids follow it.
Asked whether a loop in the web server's image would do: no, Docker binds the address before the container's program starts. lab/046's 8 containers were down since Compose cancels all pending starts at the first error, not by a dependency. Wrote findings/07: start that container last, run the command again.
Added ASM-80 and ASM-81 (ASM-66 to 79 are pull request #573's).

## [2026-12-30] lint | compose-update: review round 1 of pull request #584

Two findings, both right, both on what was recorded as the user's word. Publishing was not chosen since it adds more logic than it removes, not since its price was refused. And only moving tags are decided: a tag for each template version is our proposal, now marked so and open beside `main`, compared in options.md. ASM-81 holds for either.

## [2026-12-30] ingest | kvm-broker

Issue #588: read the code and `spec/` at 3fe72bbc and the sources of Docker, containerd, runc, Sysbox, QEMU, KVM, Nova and cloud-init. Wrote kvm-broker/. Found
that `register_container` can already ask for `/dev/kvm`, so the VM goes into a container of its own and the Docker broker stays as it is. The user's added question, how the
agent names an image, has its own page (findings/04-image-choice.md). Nothing about KVM was run: this sandbox is the one #588 describes. Added ASM-85..ASM-93; ASM-45..ASM-84
are used on other branches of origin.

## [2026-12-30] lint | kvm-broker: review round 1

Two claims corrected against their sources. KubeVirt's pod runs as root with `NET_ADMIN`, so it is no precedent for opening `/dev/kvm` by group; QEMU's documentation, which names that way, is cited
instead. gcp-vm's broker does handle bytes of the VM (it relays SSH and reads its probe's output); what sets it apart from P is that it runs no guest and opens no image. The recommendation stands.

## [2026-12-30] verdict | compose-update ASM-80, ASM-81

Pull request #589 (lab/075, lab/076). Both `doable`. Page 07 is now `doable`; 02 stays `open` by ASM-57. ASM-81 holds for the tag `main`: (a) to (d); (e) refuted for today's code, confirmed with small changes, also without the stack's unit; (f) new images on an older compose file fail while the command ends with 0.
ASM-80 needs `service_started`, not `service_healthy`; after a boot with a late address the web UI waits for the command. Recorded an unexplained fault with `docker-init`, for a real machine.

## [2026-12-30] query | compose-update: a fixed tag for each release

After (f) the user withdrew the tag `main`: a fixed version tag for each release, never moved, the images updating with the compose file. Recorded that alone in decisions.md. Wrote findings/08 (how CI numbers releases), findings/09 (where the version lives, an update's commands, the balance) and experiments/fixed-tags.md.
Recommended, not decided: the workflow's run number, and the tag in the compose file that install-host.sh writes. **New:** a new tag makes a container anew though its image is the same, so each update restarts the whole stack; ghcr.io cannot lock a tag. Balance about -250 lines, against -200 for `main`.
Added ASM-94..ASM-97 (ASM-82 to 93 are on other branches).

## [2026-12-30] lint | compose-update: review round 1 of pull request #595

One finding, right. That all four images' jobs succeeded does not say that each image is of the commit: the weekly job succeeds and leaves `main` on an older image where no package is newer. A release could then have an older image beside a newer compose file. Page 08 now has the weekly job compare the inputs too, which also repairs that image.
Of `unpushed` the comparison stays, so the balance is about -240 lines, not -250. "Cannot arrive" is said to rest on that. Added ASM-98.

## [2026-12-30] query | compose-update: the user's versions, and review round 2 of pull request #595

The user decided further: the compose file names the version, `install-host.sh` ends with `docker compose up -d`, versions are `<major>.<minor>.<bugfix>` with a rule for each part. The review withdrew its approval since the pages recommended otherwise. Rewrote findings/08 and 09, wrote findings/10 on what counts as an interface, added F8 to F12 to experiments/fixed-tags.md.
Recommended, not decided: the file names `X.Y`, which CI moves, with `pull_policy: always` and no digest; the user's yes to a digest came before the scheme and conflicts with it. No restart fetches anything. The rule was run over the last 8 pushes: two minors, one for a comment alone. Balance about -215 lines.
Corrected: a release is made with `--target`, else a push in between would be missed in the next difference. `install-host.sh` bringing the stack up changes the order of the migration. ASM-94 to 96 reworded for the scheme (none has reached the default branch); added ASM-100 to ASM-102 (ASM-99 is another branch's).

## [2026-12-30] query | compose-update: the user's answers, and the review's two gaps in the list

The user answered all questions: no digest, the file names `X.Y` with `pull_policy: always`; `docker compose up -d` is automatic enough; the minor by the list and by hand, without a guard; first release `0.1.0`; no trial on a real machine, so the `docker-init` fault stays open. By default: GitHub's mails, and old images until `docker image prune`. Recorded in decisions.md, the pages follow.
The review of pull request #595 found two gaps in the list of page 10, both right. The build cache's values are in `image.py`, which `configure-build-cache.sh` runs: now listed whole, since it hardly ever changes. And a contract gives 26 arguments as `object` alone, whose fields can change past it: now named as a hole, for the author to raise the minor by hand. All that `install-host.sh` runs or copies was followed this time.

## [2026-12-30] ingest | compose-update: the third PoC's verdicts, and the user's decisions after it

Read lab/065 to 072 and lab/level2 (pull request #600). ASM-94, 95, 97, 98, 100, 101 and 102 are `doable`; ASM-96 stays `untested`. Pages 09 and 10 are `doable` now, 08 stays `open`.
Corrected: the migration's order (the stack's unit goes before `install-host.sh`, which refuses while its file is there; lingering; a wait for systemd before the last look); the balance, about -130 to -145 lines and not -215, CI's part -10 to -15 and not -45; `install-host.sh` writes the kept options anew before it brings the stack up; `--no-renames` and the archive's comparison in CI's program; what helps against the `docker-init` fault.
Recorded as decided: it is built; one merged compose file (not run in a PoC); a sentence for the `docker-init` fault, no retry; the template's version checked in a clone only; STK-13 dropped. Open: ASM-96, the fault's cause, `make-way` and `back` in the lab's form.

## [2026-12-30] lint | compose-update: the migration before this one is gone

After the review of pull request #601, which found nothing blocking. `migrate-to-stack.py` and MIG-01 to MIG-20 went with pull request #594: corrected in migration.md, and on page 08, which still had `install-host.sh` refuse by MIG-02. The migration's last step now says that the real script needs its own check of the units, the wait for systemd included.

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

## [2027-01-01] renumber | compose-update: lab/050 → lab/075, lab/051 → lab/076

`main` has experiments of its own under 050 and 051 (OpenShell's), so this branch's `main-tag` and `web-server-last` have new numbers. Every mention in compose-update/, in assumptions.md (ASM-80, ASM-81) and in the entries above follows; "lab/050 to lab/055" in existing-projects' entry means `main`'s own.
This log, index.md and assumptions.md have the entries of `main` too, ahead of its merge. No ASM ID was used by both sides, and none is renumbered.

## [2027-01-01] query | existing-projects: the user's design, a container for each part, all access by OpenShell

Recorded the user's seven decisions of 2027-01-01 and checked them against OpenShell v0.1.15 and its Docker driver in source and documentation, pull request #606, QEMU, libslirp, Docker and CDI. Nothing was run. Wrote findings/15 to 18, with pointers on 07, 08, 13 and 14; options and index follow. Adopting OpenShell stays undecided.
The seventh, that all access goes through OpenShell without tokens or networks of ours, came after a first version (commit 384ed094) and changed it: that one had a secret for each sandbox, unix sockets in a shared volume between sandboxes (ASM-105) and a relay of ours for browsers.
Found: rules by path tell the callers of a shared service apart; `/dev/kvm` by a CDI name of our own, an exemption that OpenShell calls temporary; no UDP; no way between sandboxes; the gateway's restart ends the local VM. Proposed: QEMU in the agent's sandbox and Docker in it, against the user's Sysbox broker, which OpenShell cannot govern; a router before the VPN containers.
Corrected: page 13 kept a small GitHub minter of ours; the gateway hands out minted tokens. Added ASM-104 and ASM-106 to ASM-112 (ASM-103 is another branch's; ASM-105 was dropped before it reached the target branch and is not to be reused). Five questions for the user.

## [2027-01-01] lint | existing-projects: the user's design, review round 1

Three findings, all taken; each showed a recommendation as decided. The VM in the agent's own sandbox goes against decisions 1 and 4 too: now said on 15, 16 and the index, and a question of its own, so there are six. Docker in the VM (07) and the end of the credential proxy (13) are marked as proposed, the latter only if ASM-47 holds.

## [2027-01-01] ingest | alternatives: the whole market, from managed products to single parts

A new topic, since its question is another than existing-projects': what could replace the whole or a part, hosted services and prices included. Wrote plan, index, findings/01 to 05 and sources. Nothing was run.
Found: nothing replaces the whole. Claude Code's cloud with Projects is nearest without a new bill, Scion nearest of the self-hosted. Docker Sandboxes, set aside on 2026-12-29 for its closed source, has what OpenShell lacks or left open. Inference outweighs every platform's price; what a subscription carries is published by nobody.
Recommended, not decided: a trial by the user, a PoC of Docker Sandboxes before the decision on OpenShell, agentgateway only under option B. Added ASM-113 to ASM-118 and six questions.
Corrected in existing-projects, 03, 08, 10, index and options: iron-proxy moved and cannot pass single hosts on unread, which weakens ASM-50 as a fallback; Agent Vault has a successor; OpenShell's installer defaults to a version with two critical holes.

## [2027-01-01] lint | alternatives: review round 1 of pull request #613

Two findings, both right. smolvm has 113 published advisories, 6 critical and 44 high, not 30: that was the first page of GitHub's API. All counts on the pages were taken again over every page; the others hold. It is now named in the recommendation's trade-off.
The light month of OpenAI's Agents API was priced with 4 GB, less than the profile: now 16 GB, $230. Looking for the same elsewhere: Claude Managed Agents has at most 8 GB, less than the heavy profile, now said.

## [2027-01-01] query | alternatives: Claude Code's cloud in depth, and roles with an orchestrator there

The user's four questions on the nearest managed candidate: what it lacks, whether it is extensible, our own MCP servers, roles and an orchestrator. Wrote findings/06 and 07; plan, index, sources and page 01's pointer follow. From Anthropic's documentation of the day alone, nothing was run.
Found: every hosted session acts at GitHub as the user, so a reviewer there cannot approve a coder's pull request, and a session might approve in the user's name. A project's threads ignore a repository's MCP servers, hooks and permission rules. A server of ours can be reached over public HTTPS and can tell the environment that calls, not the session.
Scripts may start scheduled tasks by HTTP and message sessions by the CLI, as documented, with a sign-in of 30 days at most. No documented way to read or end a session from outside.
Recommended, not decided: a plain project first (ASM-118); then, only if rights by role are missed, a project for each role with one gateway of ours; threads in our containers by Remote Control where VPN and Docker must stay. Added ASM-119 to ASM-124 and two questions.
Corrected in the index: the trial's reviewer can comment, not approve.

## [2027-01-01] lint | alternatives: Claude Code's cloud, review round 1 of pull request #614

Three findings, all right. The entry above says there is no documented way to read a session from outside: wrong. `claude --teleport` copies the conversation into a terminal, and `/schedule` has Claude read a run's log. Page 07 now says what each gives and what a program still lacks; way d is no longer priced as blind, and stays behind for its driver and its sign-in. Ending a session: still not found. ASM-123 tests the first.
Keeping the repository out of the Claude GitHub App is not enough: connected by `/web-setup`, sessions reach all that the user's `gh` token does. Both conditions are now on page 06 and in ways c′ and d, and in ASM-122.
Way g needs a proxy of ours that holds the Claude login, which Anthropic's terms may bar. Now said where it is recommended, in the table of the terms and in the index, where question 6 comes before its PoC.

## [2027-01-01] ingest | alternatives: the user's answers to its six questions

Recorded on findings/08. What counts is the granularity of rights, roles and orchestration; a vendor holding the data and closed source are fine, VPNs and other agents not mandatory, the sandbox is given to nobody for now, Anthropic is not asked.
Page 07 has a new table that weighs the ways item by item against what ours enforces: on Ultra none equals it; scheduled tasks under an orchestrator of ours come nearest, and take the place of a project for each role as the way to build, if any. First recommendation now: keep roles and orchestrator, change what lies below (Docker Sandboxes), with the free trial beside it.
Costs: the rented machine, €30 a month, is in every row that needs one, in place of an owned one and a price list's example; the user's case is heavy, on Ultra, with an estimate of the overrun in the cloud. A tunnel for AnyConnect through MCP answered on page 06: single calls, no ports, not worth it alone; added ASM-125. Questions 1 to 6 closed, 7 to 9 open.

## [2027-01-01] lint | alternatives: review round 2 of pull request #614

One finding, right. Page 06 offered, as the way to a VPN that needs no code, a project's thread on the rented machine. That machine runs claude-sandbox: an agent there is on the host, and can export the secrets of all authentications (SEC-01, SEC-09, SEC-125, SEC-136, SEC-137). The page now says so, and limits the way to another machine or a container of its own.

## [2027-01-01] query | microvm: microVMs under our own stack, and OpenShell's MicroVM driver

New topic on the user's questions: could we just use microVMs, what would it make simpler, and would OpenShell's be better for us. Read: our specs and code, Kata 4.5.0, crun and libkrun, Firecracker, gVisor, Sysbox, Docker Sandboxes' pages, OpenShell v0.1.15 and its VM driver. Nothing was run.
Found: only projects with Docker on run under Sysbox, so the runtime touches little of ours. Kata with QEMU is the one microVM runtime that Docker starts with `exec`; Docker's name server does not reach its guest, and an inner Docker needs a disk of its own. About as many lines come as go. OpenShell's VM gives the agent neither root nor Docker.
Recommended, not decided: stay on Sysbox; for a stronger wall Docker Sandboxes first, Kata second. Added ASM-126 to ASM-128.

## [2027-01-01] lint | existing-projects, alternatives: pointers to microvm

Page 16's sentence on OpenShell's MicroVM driver checked again: both halves hold. Page 07 called a Docker sidecar in a small VM "the same sidecar": with Kata not by a shared network namespace, corrected. alternatives' substitute for Docker Sandboxes, smolvm, now stands behind Kata.

## [2027-01-01] lint | microvm: review round 1 of pull request #615

One finding, right: OpenShell's #5932 is reviewed, not approved, and a user has run Docker in it on x86-64, where no container started. Its comments had been read cut off. Page 03 now gives the test's result; the condition to look again, and ASM-128, is a release in which Docker runs in the guest, not the closing of #5925.
Two more points: Kata has two runtimes. Meant is the Rust one, the default; the page cited for Docker was the Go one's. Each claim now says which it is about, and ASM-126 names the runtime and its configuration. That Kata needs no restart of Docker was said too firmly: its own pages differ, Docker's reference speaks for a reload, ASM-126 tries it.
Found while rereading: nested VMs in Docker Sandboxes are missing on Linux, not everywhere.

## [2027-01-01] query | alternatives: how Scion works, and whether it could make ours simpler

The user's question on the survey's nearest self-hosted project. Wrote findings/09 from Scion's source, documentation, issues and roadmap at commit ec47c7cb of the day; plan, index, sources and pages 02 and 03 follow. Nothing was run.
Found: one App and one set of GitHub permissions for a project, none by role; a lead may start any role; events of its own App are dropped, so a review by an agent wakes nobody; Claude's login in the container; with Docker and a Hub on loopback the agents are on the host's network. A credential proxy is accepted there, without a design yet.
Corrected: the survey said Scion would take roles, orchestration and UI off us together. The UI yes, the other two not as finely as ours; its mark in the index goes from ● to ◐. The survey had also not named its experimental runtime on Docker Sandboxes, whose authors' notes now stand beside ASM-113 and ASM-114.
Recommended, not decided: leave it, no PoC, no new assumption; look again on three conditions.

## [2027-01-01] lint | alternatives: Scion, review round 1 of pull request #616

Three findings, all right, and two smaller points. The web UI's lines had the lock file, specs and models in them: 12,200, not 18,000. Every row counted again by one rule, now on the page; the total is 53,462, and what Scion could replace 29,000 to 36,000, with its sum shown.
Docker inside is under way: the main author agreed to a runtime set by the operator, Sysbox among them, in a contributor's fork that had not been looked at. Which roles a lead may start, and how many, stands in an early design, not in the code.
Branch names differ between clones and worktrees; the pace is now counted from the tag and from the publication. The recommendation stands.

## [2027-01-01] ingest | alternatives: the PoC of agentgateway as the one policy point (lab/077 to 086, pull request #618)

Read the shared stand, the ten READMEs and their results, and #618's reviews. Wrote findings/10, which answers the user's question and holds agentgateway against OpenShell in the levels design; the plan names the question and the criteria, written together with the page, as the PoC had its own beforehand. No new sources, no new assumption.
ASM-117: `untested` to `inconclusive` (lab/077). Page 04, its flag still `open`, the index, sources, existing-projects' pages 10 and 15 and its index follow. Corrected on page 04: rules inside an opened tunnel do know the caller. ASM-47 and ASM-104 to ASM-112 name OpenShell and keep their status.
Recorded as the user's: the run with a real Claude token, "Leave it open"; connections that outlive a rule taken away, "Accept it". Nothing is decided. Open for the user: the tab opening of 084, the real login, whether the levels design goes on with agentgateway.

## [2027-01-01] lint | alternatives: agentgateway as the policy point, review round 1 of pull request #619

Two findings, both right. What the page itself called first steps had no ID: added ASM-129 (Claude's real login added by agentgateway) and ASM-130 (no way round on a real host), both `untested`, so the entry above's "no new assumption" no longer holds; page 10's flag is `open`.
The gateway can also know its callers by a secret of ours (lab/078), which the comparison had left out; the question to the user on decision 7 is now that choice, with networks needed either way for "no way round".
Three more points, from the lead: what of ours lab/054 needed for one VPN; a row on "no way round"; the two architectural proposals come from the reviewer's report, relayed by the lead, not from #618 itself.

## [2027-01-02] query | alternatives: everything through agentgateway, on the trusted side too

The user decided to try it as the centre of the system and asked whether the pattern is common and what might go wrong. Wrote findings/11 from standards, the projects' documentation, agentgateway's source and advisories at v1.9.0, and our own specs; plan first, then index, sources and pointers on page 04, page 10, existing-projects' page 15 and compose-stack's page 03. Nothing was run; a second PoC runs beside it.
Found: its parts are textbook, the whole is not. agentgateway's `allow` rules widen each other, a `deny` rule that fails denies nothing, its log holds query strings. By SVC-34 an outage of the gateway of over 8 s closes every open run.
Page 10 named five settings; now seven, with strict `rp_filter` and the log's fields. compose-stack's C4 ("never by the peer address") is gone back on by the design, and named as such on both pages.
Recommended, not decided: sound under five conditions, the handshake to go last. Added ASM-131 to ASM-136, all `untested`. Six decisions are the user's.

## [2027-01-02] ingest | alternatives: the user's answer on opening another session's server in the tab

Asked on page 10, relayed by the lead: "This concerns only the browser? If so its acceptable". Checked against lab/084's README, script and log: the condition holds. Recorded there with its condition and what it accepts; the point is off the open ones on page 10 and both indexes. No assumption or status changes.

## [2027-01-02] lint | alternatives: everything through agentgateway, review round 1 of pull request #620

Two findings, both right. NIST SP 800-204 was cited against services without checks by a sentence on injection and the like; its MS-SS-2 allows a gateway to spare them, where nothing can go past it. Both sides now stand on page 11, and OWASP and NIST are named as contradicting each other.
Each warning now says how far it applies here. Two instances do not meet Istio's: the sessions still share one. The recommendation stands, its reason for condition 2 is the silent traps in the rules, not the literature.
From the lead: GHSA-865q (`h2c`), read in the advisory and v1.9.0's source, named under what is not HTTP; ASM-132, not yet on the default branch, has a probe for it.

## [2027-01-02] query | alternatives: a light service mesh for Docker stacks

The user's question. Wrote findings/12 from the candidates' own documentation. None found that is light and common; common are several networks and a reverse proxy, of which the user's design is the extreme form. No PoC, no new assumption; certificates for each container are the way back should the address fail as identity.

## [2027-01-02] query | alternatives: what else enforces zero trust for agents

The user's question, before they settle the open decisions of the central gateway. Plan first, then findings/13 from standards, drafts, product documentation and source; index, sources and pointers on pages 10, 11 and 12. Nothing was run.
Found: two families, agents shut in behind a proxy that decides and adds keys (the design's kind), and a cryptographic identity for each agent (clouds and large companies). OpenShell on Docker and GitHub's firewall give each sandbox a proxy of its own. agentgateway v1.9.0 has no listener on a unix socket.
Page 11 had not recommended a gateway for each session; page 13 does, if it proves light, and both pages say so. Anthropic's zero trust guide and OWASP's on agents are against the address as identity and against services that check nothing.
Recommended, not decided: stay with the design, try a gateway for each session. Added ASM-137, `untested`. The six agencies' guidance could not be read in the original and is cited by two reports.

## [2027-01-02] lint | alternatives: zero trust for agents, review round 1 of pull request #622

Four findings and seven points from the lead, each checked at its source, all right. The entry above is superseded where it differs.
E2B, which the page had listed, runs one proxy for many sandboxes and finds each by its source address: the design has a shipped precedent, and "shipped tools give each sandbox its own" was true of two. OpenShell keeps a TLS key inside the sandbox and lets the host in by client certificate; sandbox-runtime's sockets lead out, not in.
**The recommendation changed**: two gateways, as on page 11, and one for each session as the stronger form, since practice goes both ways and thirty gateways give up the user's "one central component". ASM-137 stays for that form. The page now names where it goes against the user's decisions, and says of the handshake: keep it for now, later a certificate, not the address alone; it and rules by op at the gateway exclude each other.
Also: Uber considered agentgateway and put identity into its SDK; maturity of sandbox-runtime and GitHub's firewall; which products' proxies add keys; the memory figures (v1.4.0, 3 s) and lab/090's, not yet merged; what OWASP's sentence is about; the two reports on the agencies' guidance are vendors'.

## [2027-01-02] ingest | alternatives: the second PoC, all security at the gateway (lab/087 to 095, pull request #621)

Read the stand, the nine READMEs, their scripts and logs, and #621's reviews. Wrote findings/14; plan first, then index, sources and pages 10 to 13. No new sources, no new assumption, nothing run.
ASM-130: `untested` to `doable` (lab/095), on a virtual machine and not bare metal. Page 10 stays `open` for ASM-129. ASM-129 and ASM-131 to ASM-137 keep their status; page 14 says what the PoC adds to each, parts of ASM-132 and ASM-133 and one figure for ASM-137.
Corrected on page 11: a crash of the gateway does not pass safely (8.7 s at 62 networks, not lab/085's 1.0 s with one session), and the way in from the host needs no secret (lab/093). The settings are now nine: seven from the PoCs, two of page 11's; the "seven" of the earlier entry counted otherwise. On page 13 lab/090 is merged.
Recorded as open decisions of the user's, with the PoC's recommendations beside pages 11's and 13's. They differ on "two gateways": identical ones against a crash, one for each side against a takeover.

## [2027-01-02] lint | alternatives: the second PoC, three points after the review of pull request #623

From the lead, each checked against lab/ and page 13. ASM-130's row names the host it was shown on, a virtual machine inside the sandbox. Page 14 names `networkAuthorization` on the gateway's ports, which the stand's table of settings leaves out, and gives page 13's view on two gateways in full: the second one comes only when the trusted side moves. No status changes.
