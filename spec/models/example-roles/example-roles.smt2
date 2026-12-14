; The example roles' model (SPEC-37): what the example roles in examples/roles/ brief their agents to
; do, as clauses "condition over situation variables → outcome values". FORMAL_MODEL.md says how it is
; read. The orchestrator plugin itself has a model of its own (SPEC-36).
;
; A situation is one moment of one task's work on one repository, seen by one of the roles: the lead
; (the example orchestrator role) choosing its next session, starting a reviewer, checking the pull
; request at the end, stepping in, ending its turn, picking an effort or handling what a session hands
; over; the reviewer giving its verdict on the pull request's head commit; the coder acting on its pull
; request; or a push of one of the roles. A requirement that only shapes a briefing's text, with no
; choice another requirement could contradict, is marked not modelled.

(sections
  "REQUIREMENTS.md: Plugins › orchestrator › Example roles")

(declare-datatype Who ((r-lead) (r-coder) (r-reviewer) (r-qe) (r-re)))
(declare-const who Who)

; --- the situation: the lead ----------------------------------------------------------------------------

; plan: which session to start first; after-re, after-qe: the next one; reported: the coder reported its
; draft pull request with green CI; approved: the reviewer approved it; stuck: whether to step in;
; turn: whether to end its turn; effort: the effort of a session it starts; handed: a reviewer handed
; over a finding or a proposal; question: a coder asked about an acceptance test or a CI workflow;
; summary: it gave the user its summary.
(declare-datatype Phase ((l-plan) (l-after-re) (l-after-qe) (l-reported) (l-approved) (l-stuck)
                         (l-turn) (l-effort) (l-handed) (l-question) (l-summary)))
(declare-const phase Phase)
(define-fun lead ((p Phase)) Bool (and (= who r-lead) (= phase p)))

(declare-const changes-reqs Bool)   ; the task changes requirements
(declare-const has-reqs Bool)       ; the repository has spec/REQUIREMENTS.md
(declare-const ci-green Bool)       ; at the end: the approved pull request's CI is green
(declare-const qe-stopped Bool)     ; a coder or reviewer session stopped by ORC-153
(declare-const no-moves Bool)       ; neither the coder nor the reviewer moves
(declare-const working Bool)        ; one of its sessions is still working
(declare-const awaiting-user Bool)  ; it waits for an answer from the user
(declare-datatype Size ((t-simple) (t-complex) (t-very)))
(declare-const size Size)
(declare-const agreed Bool)         ; the user agreed to a higher effort
(declare-const proposal Bool)       ; handed over: an architectural proposal, else a non-blocking finding
(declare-const can-tell Bool)       ; the lead can tell whether the finding is worth doing
(declare-const worth Bool)          ; the finding is worth doing (where it can tell, or as the user said)

(assert (=> (not (= who r-lead)) (= phase l-plan)))
(assert (=> (or changes-reqs has-reqs) (lead l-plan)))
(assert (=> ci-green (lead l-approved)))
(assert (=> (or qe-stopped no-moves) (lead l-stuck)))
(assert (=> (or working awaiting-user) (lead l-turn)))
(assert (=> (not (lead l-effort)) (and (= size t-simple) (not agreed))))
(assert (=> (or proposal can-tell worth) (lead l-handed)))

; --- the situation: the reviewer's verdict on the head commit ---------------------------------------------

(declare-datatype Ci ((ci-pending) (ci-green-now) (ci-red)))
(declare-const ci Ci)               ; the pull request's CI on its head commit
(declare-const draft Bool)          ; the pull request is a draft
(declare-const addressed Bool)      ; it has text that addresses the reviewer
(declare-const unreadable Bool)     ; its diff cannot be read in full
(declare-const finding Bool)        ; a blocking finding (ORC-116's list, ORC-141, ORC-142, ORC-148)
(declare-const before Int)          ; how often changes were requested on it before (0 to 2)

(define-fun reviewing () Bool (= who r-reviewer))
(define-fun finished () Bool (not (= ci ci-pending)))
(define-fun clear () Bool (and (not addressed) (not unreadable) (not finding) (= ci ci-green-now)))
(define-fun requests () Bool (and reviewing finished (not clear)))

(assert (and (<= 0 before) (<= before 2)))
(assert (=> (not (or reviewing (= who r-coder))) (and (= ci ci-green-now) (not draft) (= before 0))))
(assert (=> (not reviewing) (and (not addressed) (not unreadable) (not finding))))

; --- the situation: the coder on its pull request -------------------------------------------------------

; The reviewer's last review of the head commit: none yet, changes requested, a comment that it found
; no blocking finding (on a draft), an approval.
(declare-datatype Review ((v-none) (v-changes) (v-clear) (v-approved)))
(declare-const review Review)
(declare-const rounds Int)          ; how often changes were requested on it, the last review's included
(define-fun coding () Bool (= who r-coder))
(define-fun stopped () Bool (and coding (= review v-changes) (= rounds 3)))

(assert (=> (not coding) (and (= review v-none) (= rounds 0))))
(assert (=> coding (and (<= 0 rounds) (<= rounds 3))))
(assert (=> (and coding (= review v-changes)) (>= rounds 1)))
(assert (=> (and coding (not (= review v-changes))) (<= rounds 2)))
; A comment without a blocking finding is given on a draft with green CI, an approval on a pull request
; ready for review with green CI (ORC-116, ORC-119), of the head commit as it is now.
(assert (=> (= review v-clear) (and draft (= ci ci-green-now))))
(assert (=> (= review v-approved) (and (not draft) (= ci ci-green-now))))

; --- the situation: a push ------------------------------------------------------------------------------

(declare-datatype Path ((p-none) (p-acceptance) (p-workflows) (p-github-other) (p-spec) (p-other)))
(declare-const path Path)           ; what a push changes, where the situation is a push
(define-fun pushes ((w Who) (p Path)) Bool (and (= who w) (= path p)))
(assert (=> (not (= path p-none)) (and (= phase l-plan) (= ci ci-green-now) (not draft) (= before 0)
                                       (= review v-none))))
(assert (=> (= who r-lead) (= path p-none)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome first-session (re coder-own-branch) (lead l-plan))
(outcome next-session (qe coder) (or (lead l-after-re) (lead l-after-qe)))
(outcome starts-reviewer (yes) false)
(outcome lead-checks-ci (yes no) (or (lead l-reported) (lead l-approved)))
(outcome repo-done (yes no) (lead l-approved))
(outcome steps-in (yes no) (lead l-stuck))
(outcome ends-turn (may no) (lead l-turn))
(outcome effort (low medium higher) (lead l-effort))
(outcome handed (decides asks) (and (lead l-handed) (not proposal)))
(outcome in-summary (yes) false)                   ; named in the summary to the user
(outcome to-task (no) false)
(outcome coder-question (to-qe) false)
(outcome after-summary (delete-sessions) false)
(outcome lead-writes (nothing) false)
(outcome verdict (request-changes approve comment wait) reviewing)
(outcome reviewer-after (stays stops done) (and reviewing finished))
(outcome fixes-ci (yes no) (and coding (= ci ci-red)))
(outcome drafts-first (yes) false)
(outcome marks-ready (yes no) (and coding draft (not (= review v-changes))))
(outcome fixes-review (yes no) (and coding (= review v-changes)))
(outcome coder-stops (yes) false)
(outcome task-finished (yes no) coding)
(outcome push (allowed refused) (or (and (not (= path p-none)) (or (= who r-qe) (= who r-re)))
                                    (pushes r-coder p-acceptance) (pushes r-coder p-workflows)
                                    (pushes r-coder p-github-other)))

; --- REQUIREMENTS.md: Plugins › orchestrator › Example roles -------------------------------------------

; The lead
(clause ORC-104@f1ca46246c8a (lead l-approved) (lead-checks-ci yes))
(clause ORC-104@f1ca46246c8a (and (lead l-approved) ci-green) (repo-done yes))
(clause ORC-104@f1ca46246c8a (and (lead l-approved) (not ci-green)) (repo-done no))
(not-modelled ORC-105@3c9028ccb692 "how the lead watches its sessions, wait_sessions not sleep: no choice of this model")
(clause ORC-106@02ca4af55072 (lead l-summary) (after-summary delete-sessions))
(not-modelled ORC-107@fb75327281a9 "a check the lead makes on each pull request's mergeability: no choice another requirement makes")
(clause ORC-121@64a62302b025 (lead l-reported) (starts-reviewer yes) (lead-checks-ci no))
(clause ORC-122@8f158c1b0f2f (and (lead l-handed) (not proposal) can-tell) (handed decides))
(clause ORC-122@8f158c1b0f2f (and (lead l-handed) (not proposal) (not can-tell)) (handed asks))
(clause ORC-123@531074320486 (and (lead l-handed) (not proposal) worth) (in-summary yes) (to-task no))
(clause ORC-128@406987056f1b (and (lead l-handed) proposal) (in-summary yes) (to-task no))
(clause ORC-167@eed37ac2ee60 (= who r-lead) (lead-writes nothing))
(not-modelled ORC-132@75e774b8fff3 "what the lead leaves out of a coder's task: the briefing's text")
(clause ORC-139@9f2359c34393 (lead l-after-re) (next-session qe))
(clause ORC-139@9f2359c34393 (lead l-after-qe) (next-session coder))
(clause ORC-166@7d1a54ee9c98 (and (lead l-plan) changes-reqs has-reqs) (first-session re))
(clause ORC-140@4ee11e772571 (lead l-question) (coder-question to-qe))
(clause ORC-149@6bc028512f9c (and (lead l-plan) (or (not changes-reqs) (not has-reqs))) (first-session coder-own-branch))
(clause ORC-150@23e1eae37157 (and (lead l-effort) (= size t-simple)) (effort low))
(clause ORC-150@23e1eae37157 (and (lead l-effort) (= size t-complex)) (effort medium))
(clause ORC-150@23e1eae37157 (and (lead l-effort) (= size t-very) agreed) (effort higher))
(clause ORC-154@3af5d27d9ff0 (and (lead l-turn) (or (not working) awaiting-user)) (ends-turn may))
(clause ORC-154@3af5d27d9ff0 (and (lead l-turn) working (not awaiting-user)) (ends-turn no))
(clause ORC-147@7d25d7dcc5a7 (and (lead l-stuck) (or qe-stopped no-moves)) (steps-in yes))
(clause ORC-147@7d25d7dcc5a7 (and (lead l-stuck) (not qe-stopped) (not no-moves)) (steps-in no))

; The reviewer
(clause ORC-116@050694a28204 (and reviewing (not finished)) (verdict wait))
(clause ORC-116@050694a28204 requests (verdict request-changes))
(not-modelled ORC-117@f8e00c5894a5 "what does not block: the situation's finding is false for it")
(not-modelled ORC-118@327692241a46 "what the reviewer posts in the pull request: the briefing's text")
(clause ORC-119@09db872e0349 (and reviewing finished clear (not draft)) (verdict approve) (reviewer-after done))
(clause ORC-119@09db872e0349 (and reviewing finished clear draft) (verdict comment) (reviewer-after stays))
(not-modelled ORC-120@25c813c7a5d7 "where the reviewer lists non-blocking findings: the briefing's text")
(not-modelled ORC-127@d611118bee94 "where the reviewer names architectural proposals: the briefing's text")
(clause ORC-151@b99d730a63d1 (and requests (< before 2)) (reviewer-after stays))
(clause ORC-153@3bd4d2938c5f (and requests (= before 2)) (reviewer-after stops))
(clause ORC-153@3bd4d2938c5f stopped (fixes-review no) (fixes-ci no) (coder-stops yes))
(not-modelled ORC-141@f54aef60cb90 "a blocking finding: the situation's finding")
(not-modelled ORC-142@2e4581f0a9f5 "a blocking finding: the situation's finding")
(not-modelled ORC-148@cdc72c9a08e0 "what the reviewer may report as a bug: the situation's finding")

; The coder
(not-modelled ORC-131@53b122157545 "what the coder implements first: the briefing's text")
(not-modelled ORC-124@d5eb794461e8 "the coder's scope: the briefing's text")
(not-modelled ORC-125@7a3e8977c883 "how the coder fixes findings: the briefing's text")
(not-modelled ORC-126@e41652932b7f "where the coder puts what it notices: the briefing's text")
(clause ORC-152@559ef50dd99c (and coding (= review v-changes) (< rounds 3)) (fixes-review yes))
(clause ORC-152@559ef50dd99c (and coding (= review v-approved)) (task-finished yes))
(clause ORC-152@559ef50dd99c (and coding (not (= review v-approved))) (task-finished no))
(clause ORC-168@3f591d953981 (and coding (= ci ci-red) (not stopped)) (fixes-ci yes))
(clause ORC-145@4b8e5e18f172 (and coding draft (= review v-clear)) (marks-ready yes))
(clause ORC-145@4b8e5e18f172 (and coding draft (= review v-none)) (marks-ready no))
(clause ORC-146@c7dfa574456a (and coding (not draft) (= ci ci-red)) (drafts-first yes))
(clause ORC-138@9257b38c593c (and (= who r-coder) (or (= path p-acceptance) (= path p-workflows) (= path p-github-other))) (push refused))

; The quality engineer
(not-modelled ORC-133@5f87fe5cdb65 "what and where the quality engineer tests: the briefing's text")
(not-modelled ORC-134@6c50428e59b5 "how its tests fail: the briefing's text")
(clause ORC-135@def323e1b5da (or (pushes r-qe p-acceptance) (pushes r-qe p-workflows)) (push allowed))
(clause ORC-135@def323e1b5da (or (pushes r-qe p-github-other) (pushes r-qe p-spec) (pushes r-qe p-other)) (push refused))
(not-modelled ORC-136@5597f0cce25f "what the quality engineer names in its final message: the briefing's text")
(not-modelled ORC-137@0704c413fc4d "a standalone fact: it asks rather than guesses")
(not-modelled ORC-155@6da215e71c41 "how the quality engineer keeps CI short: the briefing's text")
(not-modelled ORC-156@77d1db2b0c1e "the quality engineer's responsibility in later rounds: the briefing's text")
(not-modelled ORC-143@c1733fde82e4 "the CI layout the quality engineer keeps: the briefing's text, CI-01..CI-05 its subject")
(not-modelled ORC-144@b9008003a00c "which tests it runs locally: the briefing's text")

; The requirements engineer
(clause ORC-164@1483c939a57b (pushes r-re p-spec) (push allowed))
(clause ORC-164@1483c939a57b (and (= who r-re) (not (= path p-none)) (not (= path p-spec))) (push refused))
(not-modelled ORC-165@cc9f996d46b4 "how the requirements engineer writes requirements down: the briefing's text")

; --- waivers ----------------------------------------------------------------------------------------------

(waive gap effort (and (lead l-effort) (= size t-very) (not agreed))
  "ORC-150 leaves open whether a very complex task runs at low or medium until the user agrees to more")
