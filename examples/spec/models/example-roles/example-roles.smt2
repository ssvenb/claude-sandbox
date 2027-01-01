; The example roles' model: what the example roles in examples/roles/ brief their agents to do,
; as clauses "condition over situation variables → outcome values". FORMAL_MODEL.md says how it is read.
;
; A requirement here says what a role's briefing tells its agent; the model takes what the agent is told
; to do as the outcome. What it models is where the roles meet: the lead's plan for one repository and
; the review cycle of one pull request between the coder, the reviewer and the lead. A situation is one
; step of it, with what the acting agent finds:
;   - plan: the lead picks the first session for a repository (does the task change a requirement, does
;     the repository have spec/REQUIREMENTS.md, is its work split, is there an integration branch);
;   - lead-research: the lead is to start a researcher or a PoC engineer (author says which), also to relay
;     verdicts (ORC-256): is there an integration branch, does the session build on another's unmerged work;
;   - lead-conflict: files of a pull request's branch conflict with its base branch (under the quality engineer's
;     push paths, under lab/, under .github/spec/, elsewhere): which role brings it up to date (ORC-107);
;   - look: the reviewer, messaged by its triggers (ORC-278), looks at its pull request after a push or after
;     the coder marked it ready (is it a draft, is CI still running on its head commit);
;   - verdict: the reviewer reviews the head commit (draft or not, its CI, a blocking finding other than
;     red CI, how many times it requested changes before);
;   - coder-review: the pull request's author (a coder, a researcher, ORC-207, or a PoC engineer, ORC-250) reads the reviewer's
;     latest review of its head commit;
;   - coder-ci: the author is messaged that CI has finished on its head commit (its triggers, ORC-277);
;   - lead-status: wait_sessions has reported that the author's session's status changed (it ended its turn,
;     ORC-218, ORC-162, ORC-281), its report in its messages, which wait_sessions does not surface (ORC-97);
;   - lead-report: the author has reported its draft pull request with green CI, and, where a quality engineer wrote
;     acceptance tests on its branch, what that one has reported of them since (nothing yet, that the code misses a
;     requirement, or no such miss: ORC-308);
;   - lead-watch: the lead watches its sessions while the cycle runs (is it stuck);
;   - lead-watch also stands for the lead before the approval of a researcher's or a PoC engineer's pull
;     request (ORC-214, ORC-255);
;   - lead-approved: the reviewer has approved the pull request (into the default branch, or into an
;     integration branch, merged already by the repository's own workflow or not);
; A researcher's or a PoC engineer's pull request whose head commit no check started on counts as green CI (ORC-208): the
; situation's ci is that count.
;   - lead-all-merged: every part's, researcher's and PoC engineer's pull request is merged into the
;     repository's integration branch, and none is still to come;
;   - lead-branch-ci: the lead is messaged by its triggers (ORC-286) that CI finished on the repository's
;     default branch or on its own branch (its integration branch), passed or failed, and, on its own
;     branch, whether the session whose work it is is live and acting on a failure;
;   - target-event: a coder, reviewer, researcher, PoC engineer or quality engineer is messaged by its
;     triggers of an event on its target branch, not its own: whether it reports failed CI, and whether
;     the failure comes from its own branch's changes (ORC-289).
; Between these steps an agent ends its turn and goes on when messaged (ORC-280): the outcome coder-ends-turn,
; the reviewer's look-does end-turn. Every other briefing instruction bears on none of these steps: it is not
; modelled, with its reason.

(sections
  "REQUIREMENTS.md: Example files"
  "REQUIREMENTS.md: Example roles")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Step ((s-plan) (s-lead-research) (s-lead-conflict) (s-look) (s-verdict) (s-coder-review) (s-coder-ci)
                        (s-lead-status) (s-lead-report) (s-lead-watch) (s-lead-approved) (s-lead-all-merged)
                        (s-lead-branch-ci) (s-target-event)))
(declare-const step Step)
(define-fun plan () Bool (= step s-plan))
(define-fun lead-research () Bool (= step s-lead-research))
(define-fun lead-conflict () Bool (= step s-lead-conflict))
(define-fun look () Bool (= step s-look))
(define-fun verdict () Bool (= step s-verdict))
(define-fun coder-review () Bool (= step s-coder-review))
(define-fun coder-ci () Bool (= step s-coder-ci))
(define-fun lead-status () Bool (= step s-lead-status))
(define-fun lead-report () Bool (= step s-lead-report))
(define-fun lead-watch () Bool (= step s-lead-watch))
(define-fun lead-approved () Bool (= step s-lead-approved))
(define-fun lead-all-merged () Bool (= step s-lead-all-merged))
(define-fun lead-branch-ci () Bool (= step s-lead-branch-ci))
(define-fun target-event () Bool (= step s-target-event))

; The lead's plan.
(declare-const changes-req Bool)   ; the task changes a requirement (not a bug fix, not a change the requirements cover)
(declare-const has-req Bool)       ; the repository has spec/REQUIREMENTS.md
(declare-const changes-ci Bool)    ; the task changes a file under .github/ outside .github/spec/
(declare-const split Bool)         ; the lead splits the repository's work into more than one part (ORC-193)
(declare-const int-exists Bool)    ; the lead has created the repository's integration branch already (ORC-193)
(declare-const waits Bool)         ; what it is to start builds on another session's work, whose pull request is not
                                   ; merged into the integration branch yet
(assert (=> waits int-exists))     ; that pull request targets the integration branch
(define-fun plan-on-int () Bool (and plan (or split int-exists)))   ; a part's work, or the whole as one part

(declare-const int-refused Bool)   ; create_branch is refused or fails there (ORC-184, ORC-189)
(assert (=> int-refused (and (not int-exists) (or plan-on-int lead-research))))

; The conflicted files of a pull request's branch, merged into its base branch.
(declare-const c-qe Bool)          ; one under the quality engineer's push paths (acceptance/ folders, .github/ but .github/spec/)
(declare-const c-lab Bool)         ; one under lab/
(declare-const c-ci-spec Bool)     ; one under .github/spec/
(declare-const c-other Bool)       ; one under none of these
(define-fun c-rest () Bool (or c-qe c-lab c-other))
(assert (= lead-conflict (or c-rest c-ci-spec)))

; The pull request.
(declare-datatype Ci ((green) (red) (pending)))
(declare-const ci Ci)              ; its CI on its head commit
(declare-const draft Bool)         ; it is a draft
(declare-const findings Bool)      ; a blocking finding other than red CI (ORC-116's text that addresses it, an
                                   ; unreadable diff, ORC-116's list, ORC-141, ORC-142)
(declare-const rounds Int)         ; how many times the reviewer requested changes before this review
(declare-const rereview Bool)      ; it requested changes before, or the coder turned it back into a draft since
(declare-datatype Author ((a-coder) (a-researcher) (a-poc)))
(declare-const author Author)      ; who opened the pull request: a coder, a researcher (ORC-207) or a PoC engineer (ORC-250)
(define-fun by-coder () Bool (= author a-coder))
(define-fun by-researcher () Bool (= author a-researcher))
(define-fun by-poc () Bool (= author a-poc))
(declare-const after-comment Bool) ; it said no blocking finding on the draft, and the coder marked it ready since
(assert (and (>= rounds 0) (<= rounds 2)))   ; after a third request of changes it reviews no more (ORC-153)
(assert (not (and rereview after-comment)))
(assert (=> after-comment (not draft)))
(assert (=> (and (or look verdict) (not draft)) (or rereview after-comment)))   ; ready only after the comment (ORC-145)
(assert (=> (and (or look verdict) (not rereview)) (= rounds 0)))
(assert (=> look (or rereview after-comment)))   ; a look is at a change since its last review
; A verdict is given on a head commit whose CI has finished: the first review is started on the coder's
; report of green CI (ORC-121), later ones once CI has finished (ORC-119, ORC-151: the look step).
(assert (=> verdict (not (= ci pending))))
(define-fun request-now () Bool (or findings (= ci red)))
(define-fun approve-now () Bool (and (not draft) (not findings) (= ci green)))

; The coder's reading of the latest review of its head commit.
(declare-datatype Seen ((v-request) (v-comment) (v-approve)))
(declare-const seen Seen)
(declare-const n Int)              ; with this one, how many times the reviewer requested changes
(assert (and (>= n 0) (<= n 3)))
(assert (=> (and coder-review (= seen v-request)) (>= n 1)))
(assert (=> (and coder-review (= seen v-approve)) (and (= ci green) (not draft))))
(assert (=> (and coder-review (= seen v-comment)) draft))
(assert (=> coder-ci (not (= ci pending))))

(declare-const cannot-fix Bool)   ; the author cannot get its CI green itself (ORC-230, ORC-207, ORC-250)
(declare-const stuck Bool)         ; its sessions stopped at a third request of changes, or neither moves
(declare-const pr-int Bool)        ; the pull request targets an integration branch (a part's, ORC-193, and
                                   ; every researcher's and PoC engineer's the lead started, ORC-212, ORC-253)
(declare-const merged Bool)        ; it is merged already (by the repository's own workflow)
(assert (=> (not pr-int) (not merged)))
(declare-const renumbered Bool)    ; its author renumbered an ASM ID or a lab/ experiment, and its CI is red only because
                                   ; the other role's folder still names the old number (ORC-293)
(assert (=> renumbered (and (= ci red) (not by-coder) (or look coder-ci lead-watch))))   ; no verdict on it (ORC-294)
(assert (=> renumbered (not stuck)))                    ; not a stuck cycle (ORC-292)
(assert (=> (and renumbered coder-ci) cannot-fix))      ; only the other role can fix it: ORC-230's report
(assert (=> (and (or lead-status lead-report lead-watch lead-approved) (not by-coder)) pr-int))
(assert (=> lead-research (not by-coder)))

; The quality engineer's validation of its acceptance tests against the code the author reported (ORC-306, ORC-308).
(declare-datatype Validation ((no-tests) (due) (missed) (validated)))   ; no tests of a quality engineer's on the branch;
                                   ; not validated on this code yet; the code misses a requirement; no such miss
(declare-const validation Validation)
(assert (=> (not (and lead-report by-coder)) (= validation no-tests)))   ; on a coder's pull request alone (ORC-139)

; The lead messaged of CI on a branch (ORC-286), and an agent messaged of an event on its target branch.
(declare-const on-default Bool)    ; the lead's message names the default branch, else its own branch
(declare-const acting Bool)        ; on its own branch: the session whose work it is is live and acting on the failure
(declare-const related Bool)       ; the target branch's failure comes from the agent's own branch's changes
(assert (=> (or lead-branch-ci target-event) (not (= ci pending))))   ; CI has finished: passed or failed
(assert (=> (not lead-branch-ci) (and (not on-default) (not acting))))
(assert (=> (not target-event) (not related)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome first (requirements-engineer quality-engineer coder) plan)       ; the first session the lead starts for the repository
(outcome after-re (quality-engineer) false)              ; the session it starts after the requirements engineer
(outcome ci-by (quality-engineer) (and plan changes-ci)) ; who makes the task's changes under .github/, before the coder starts
(outcome look-does (review end-turn) look)               ; the reviewer, at a change since its last review: review, or end its turn until messaged
(outcome review (request comment approve) verdict)       ; its verdict
(outcome round (counts) false)                           ; the verdict counts as a round
(outcome reviewer-next (stays stops done) verdict)       ; the reviewer, after its verdict
(outcome coder-does (fix stop mark-ready finish) coder-review)   ; the coder, on the review
(outcome ci-does (fix report report-stuck) (and coder-ci (or (= ci red) draft)))
(outcome coder-ends-turn (yes) false)                    ; the author ends its turn, to go on when messaged (ORC-218, ORC-280)
(outcome undo-ready (yes) false)                         ; the coder turns the pull request back into a draft first
(outcome lead-reads (read-session) lead-status)          ; the lead, on the status change: reads the author's session for its report
(outcome lead-does (start-reviewer have-validated hand-to-coder) lead-report)   ; the lead, on the coder's report, or the quality engineer's after it
(outcome lead-checks-ci (yes no) (or lead-status lead-report lead-watch lead-approved))   ; the lead checks the pull request's CI itself
(outcome lead-finishes (no) false)                       ; the lead finishes the repository's work
(outcome steps-in (yes no) lead-watch)                   ; the lead steps into the cycle, asking the user
(outcome int-branch (create) (and (or plan-on-int lead-research) (not int-exists)))   ; the lead creates an integration branch first
(outcome session-on (integration) (or plan-on-int lead-research))   ; the session's target, and the base of a branch of its own
(outcome session-starts (no) (or (and (or plan lead-research) waits) (and lead-research int-refused)))   ; the lead starts it now
(outcome asks-how (yes) int-refused)                     ; the lead asks the user how to go on without an integration branch
(outcome updates (qe poc coder poc-then-coder requirements-engineer ask-user) lead-conflict)   ; who brings the conflicted branch up to date
(outcome ci-spec-first (yes) (and lead-conflict c-ci-spec c-rest))   ; the requirements engineer pushes the .github/spec/ files before it
(outcome other-role (makes-matching-change) (and lead-watch renumbered))   ; the lead has the other role follow the renumbering
(outcome lead-merges (yes no) (and pr-int (or lead-report lead-watch lead-approved)))   ; the lead merges the part's pull request
(outcome final (coder-then-reviewer) lead-all-merged)
(outcome uses-results (no) false)                        ; the lead uses a researcher's or a PoC engineer's results
(outcome lead-ci-does (read-then-fix-or-ask instruct leave nothing) lead-branch-ci)   ; the lead, on its trigger's message
(outcome target-does (act-as-own nothing) target-event)  ; the agent, on an event of its target branch

; --- REQUIREMENTS.md: Example roles ---------------------------------------------------------------------

; The lead's plan.
(clause ORC-164@8ccb779d2703 (and plan changes-req has-req) (first requirements-engineer))
(clause ORC-139@d159cd2e7dc7 (and plan changes-req has-req) (after-re quality-engineer))
(clause ORC-149@30a222ff5a49 (and plan (or (not changes-req) (not has-req)) (not changes-ci)) (first coder))
(clause ORC-149@30a222ff5a49 (and plan (or (not changes-req) (not has-req)) changes-ci) (first quality-engineer))
(clause ORC-310@9154549de7d1 (and plan changes-ci) (ci-by quality-engineer))

; The reviewer.
(clause ORC-151@883b1025f583 (and look rereview (= ci pending)) (look-does end-turn))
(clause ORC-151@883b1025f583 (and look rereview (not (= ci pending)) (not renumbered)) (look-does review))
(clause ORC-119@14c7ff10bfd5 (and look after-comment (= ci pending)) (look-does end-turn))
(clause ORC-119@14c7ff10bfd5 (and look after-comment (not (= ci pending)) (not renumbered)) (look-does review))
(clause ORC-294@29d798627c39 (and look renumbered) (look-does end-turn))
(clause ORC-116@8d5b675b1d7b (and verdict request-now) (review request))
(not-modelled ORC-304@9d39e37a8253 "what the reviewer reads and one more blocking finding: a standalone fact of its briefing, which ORC-116 names")
(clause ORC-119@14c7ff10bfd5 (and verdict approve-now) (review approve))
(clause ORC-119@14c7ff10bfd5 (and verdict draft (not findings) (= ci green)) (review comment))
(clause ORC-153@38920dfe32bb (and verdict request-now) (round counts))
(clause ORC-153@38920dfe32bb (and verdict request-now (= rounds 2)) (reviewer-next stops))
(clause ORC-151@883b1025f583 (and verdict (not approve-now) (not (and request-now (= rounds 2)))) (reviewer-next stays))
(clause ORC-151@883b1025f583 (and verdict approve-now) (reviewer-next done))

; The coder.
(clause ORC-152@5ec4116ca75a (and by-coder coder-review (= seen v-request) (<= n 2)) (coder-does fix) (coder-ends-turn yes))
(clause ORC-153@38920dfe32bb (and by-coder coder-review (= seen v-request) (= n 3)) (coder-does stop))
(clause ORC-145@4b8e5e18f172 (and by-coder coder-review (= seen v-comment)) (coder-does mark-ready))
(clause ORC-152@5ec4116ca75a (and by-coder coder-review (= seen v-approve)) (coder-does finish))
(clause ORC-175@be3b0493ec71 (and by-coder coder-ci (= ci red) (not cannot-fix)) (ci-does fix) (coder-ends-turn yes))
(clause ORC-230@23044cb254d8 (and by-coder coder-ci (= ci red) cannot-fix) (ci-does report-stuck) (coder-ends-turn yes))
(clause ORC-162@7bab5b362846 (and by-coder coder-ci draft (= ci green)) (ci-does report) (coder-ends-turn yes))
(clause ORC-146@1e0845fad3c8 (and by-coder coder-ci (not draft) (= ci red)) (undo-ready yes) (coder-ends-turn yes))

; The researcher: its pull request through CI and review as the coder's (ORC-207).
(clause ORC-207@34632a61998e (and by-researcher coder-review (= seen v-request) (<= n 2)) (coder-does fix) (coder-ends-turn yes))
(clause ORC-207@34632a61998e (and by-researcher coder-review (= seen v-request) (= n 3)) (coder-does stop))
(clause ORC-207@34632a61998e (and by-researcher coder-review (= seen v-comment)) (coder-does mark-ready))
(clause ORC-207@34632a61998e (and by-researcher coder-review (= seen v-approve)) (coder-does finish))
(clause ORC-207@34632a61998e (and by-researcher coder-ci (= ci red) (not cannot-fix)) (ci-does fix) (coder-ends-turn yes))
(clause ORC-207@34632a61998e (and by-researcher coder-ci (= ci red) cannot-fix) (ci-does report-stuck) (coder-ends-turn yes))
(clause ORC-207@34632a61998e (and by-researcher coder-ci draft (= ci green)) (ci-does report) (coder-ends-turn yes))
(clause ORC-207@34632a61998e (and by-researcher coder-ci (not draft) (= ci red)) (undo-ready yes) (coder-ends-turn yes))

; The PoC engineer: its pull request through CI and review as the coder's (ORC-250).
(clause ORC-250@61c63a003ca4 (and by-poc coder-review (= seen v-request) (<= n 2)) (coder-does fix) (coder-ends-turn yes))
(clause ORC-250@61c63a003ca4 (and by-poc coder-review (= seen v-request) (= n 3)) (coder-does stop))
(clause ORC-250@61c63a003ca4 (and by-poc coder-review (= seen v-comment)) (coder-does mark-ready))
(clause ORC-250@61c63a003ca4 (and by-poc coder-review (= seen v-approve)) (coder-does finish))
(clause ORC-250@61c63a003ca4 (and by-poc coder-ci (= ci red) (not cannot-fix)) (ci-does fix) (coder-ends-turn yes))
(clause ORC-250@61c63a003ca4 (and by-poc coder-ci (= ci red) cannot-fix) (ci-does report-stuck) (coder-ends-turn yes))
(clause ORC-250@61c63a003ca4 (and by-poc coder-ci draft (= ci green)) (ci-does report) (coder-ends-turn yes))
(clause ORC-250@61c63a003ca4 (and by-poc coder-ci (not draft) (= ci red)) (undo-ready yes) (coder-ends-turn yes))

; The lead.
(clause ORC-121@4aa19c37a453 (and by-coder lead-status) (lead-reads read-session) (lead-checks-ci no))
(clause ORC-121@4aa19c37a453 (and by-coder lead-report (or (= validation no-tests) (= validation validated))) (lead-does start-reviewer) (lead-checks-ci no))
(clause ORC-308@48c22da2ef83 (and by-coder lead-report (= validation due)) (lead-does have-validated))
(clause ORC-308@48c22da2ef83 (and by-coder lead-report (= validation missed)) (lead-does hand-to-coder))
(clause ORC-213@891f39af419d (and by-researcher lead-status) (lead-reads read-session) (lead-checks-ci no))
(clause ORC-213@891f39af419d (and by-researcher lead-report) (lead-does start-reviewer) (lead-checks-ci no))
(clause ORC-214@81022a4dcbfc (and by-researcher (or lead-report lead-watch)) (uses-results no))
(clause ORC-254@4c5d46228b41 (and by-poc lead-status) (lead-reads read-session) (lead-checks-ci no))
(clause ORC-254@4c5d46228b41 (and by-poc lead-report) (lead-does start-reviewer) (lead-checks-ci no))
(clause ORC-255@2a7b9cdfa501 (and by-poc (or lead-report lead-watch)) (uses-results no))
(clause ORC-292@e5323b5fc1f5 (and lead-watch renumbered) (other-role makes-matching-change))
(clause ORC-104@290bf247809e (or lead-report lead-watch) (lead-checks-ci no))
(clause ORC-104@290bf247809e lead-approved (lead-checks-ci yes))
(clause ORC-104@290bf247809e (and lead-approved (not (= ci green))) (lead-finishes no))
(clause ORC-147@a35f10c90588 (and lead-watch stuck) (steps-in yes))
(clause ORC-147@a35f10c90588 (and lead-watch (not stuck)) (steps-in no))
(clause ORC-193@24c7b6ef5e79 (and plan split (not int-exists)) (int-branch create))
(clause ORC-193@24c7b6ef5e79 (and lead-research (not int-exists)) (int-branch create))
(clause ORC-193@24c7b6ef5e79 plan-on-int (session-on integration))
(clause ORC-193@24c7b6ef5e79 (and plan waits) (session-starts no))
(clause ORC-290@6f83bdc1f49d int-refused (asks-how yes))
(clause ORC-290@6f83bdc1f49d (and lead-research int-refused) (session-starts no))
(clause ORC-107@037c2e3f293a (and lead-conflict c-qe (not c-lab) (not c-other)) (updates qe))
(clause ORC-107@037c2e3f293a (and lead-conflict c-qe (or c-lab c-other)) (updates ask-user))
(clause ORC-107@037c2e3f293a (and lead-conflict (not c-qe) c-lab (not c-other)) (updates poc))
(clause ORC-107@037c2e3f293a (and lead-conflict (not c-qe) c-lab c-other) (updates poc-then-coder))
(clause ORC-107@037c2e3f293a (and lead-conflict (not c-qe) (not c-lab) c-other) (updates coder))
(clause ORC-107@037c2e3f293a (and lead-conflict c-ci-spec (not c-rest)) (updates requirements-engineer))
(clause ORC-107@037c2e3f293a (and lead-conflict c-ci-spec c-rest) (ci-spec-first yes))
(clause ORC-212@a25625866196 (and lead-research by-researcher) (session-on integration))
(clause ORC-212@a25625866196 (and lead-research by-researcher waits) (session-starts no))
(clause ORC-253@e77eef1fa95e (and lead-research by-poc) (session-on integration))
(clause ORC-253@e77eef1fa95e (and lead-research by-poc waits) (session-starts no))
(clause ORC-194@732f5aef3a0d (and pr-int (or lead-report lead-watch)) (lead-merges no))
(clause ORC-194@732f5aef3a0d (and pr-int lead-approved (= ci green) (not merged)) (lead-merges yes))
(clause ORC-194@732f5aef3a0d (and pr-int lead-approved (or (not (= ci green)) merged)) (lead-merges no))
(clause ORC-195@1a7605a8776c lead-all-merged (final coder-then-reviewer))
(clause ORC-287@49b044554b24 (and lead-branch-ci on-default (= ci red)) (lead-ci-does read-then-fix-or-ask))
(clause ORC-287@49b044554b24 (and lead-branch-ci on-default (= ci green)) (lead-ci-does nothing))
(clause ORC-288@b64b56bf9760 (and lead-branch-ci (not on-default) (= ci red) (not acting)) (lead-ci-does instruct))
(clause ORC-288@b64b56bf9760 (and lead-branch-ci (not on-default) (= ci red) acting) (lead-ci-does leave))
(clause ORC-288@b64b56bf9760 (and lead-branch-ci (not on-default) (= ci green)) (lead-ci-does nothing))
(clause ORC-289@891ceee74d80 (and target-event (= ci red) related) (target-does act-as-own))
(clause ORC-289@891ceee74d80 (and target-event (or (= ci green) (not related))) (target-does nothing))

; Briefing instructions that bear on none of the steps above.
(not-modelled ORC-105@2b43300576c2 "how the lead waits for and reads its sessions (wait_sessions, no sleep, read_session on a change of status or question): no step of the cycle")
(not-modelled ORC-106@02ca4af55072 "the lead deleting its sessions after its summary: no step of the cycle")
(not-modelled ORC-196@6a5e6fd211ee "what the reviewer reviews of a pull request from an integration branch: the situation's findings")
(not-modelled ORC-117@f8e00c5894a5 "what the reviewer counts as not blocking: the situation's findings")
(not-modelled ORC-118@327692241a46 "what the reviewer posts in the pull request: no outcome of the cycle")
(not-modelled ORC-120@25c813c7a5d7 "what the reviewer's final message holds: no outcome of the cycle")
(not-modelled ORC-127@d611118bee94 "what the reviewer's final message holds: no outcome of the cycle")
(not-modelled ORC-122@8f158c1b0f2f "how the lead judges the reviewer's non-blocking findings: no step of the cycle")
(not-modelled ORC-123@a02c590b3581 "what the lead's summary holds: no step of the cycle")
(not-modelled ORC-128@2be57f223372 "what the lead's summary holds: no step of the cycle")
(not-modelled ORC-163@e44b9b9a2e42 "that the lead writes to no repository but through create_branch and merge_pull_request: a standalone fact, cannot conflict")
(not-modelled ORC-132@75e774b8fff3 "what the coder's task leaves out: no step of the cycle")
(not-modelled ORC-131@773b0ea74281 "what the coder implements first: no step of the cycle")
(not-modelled ORC-124@d5eb794461e8 "the coder's scope: no step of the cycle")
(not-modelled ORC-218@84d3c20ec2fc "the coder ending its turn after opening its draft: before the cycle's first step; its later turns are the coder-ends-turn of ORC-152, ORC-162, ORC-175, ORC-146")
(not-modelled ORC-125@7a3e8977c883 "how the coder fixes findings: the fix that ORC-152 has it do")
(not-modelled ORC-126@e41652932b7f "what the coder's final message holds: no step of the cycle")
(not-modelled ORC-133@b7620269fb92 "the quality engineer's acceptance tests: no step of the review cycle")
(not-modelled ORC-134@ad18a80d65b8 "that the quality engineer's tests cause no import or collection error, and need not be shown to fail: no step of the review cycle")
(not-modelled ORC-135@4f3dc3938a1a "the quality engineer's push paths: a standalone fact, the tokens' model (SPEC-32) holds allowedPaths")
(not-modelled ORC-136@35215c1857d6 "the quality engineer ending its turn until CI is messaged, and what its final message holds: no step of the review cycle")
(not-modelled ORC-306@ea9ade2efc81 "how the quality engineer validates its tests: the lead's lead-report step has it do so (ORC-308)")
(not-modelled ORC-137@0704c413fc4d "when the quality engineer asks its user: no step of the review cycle")
(not-modelled ORC-155@04d990f2c034 "the quality engineer's watch on CI run times: no step of the review cycle")
(not-modelled ORC-156@77d1db2b0c1e "the quality engineer's watch on CI run times: no step of the review cycle")
(not-modelled ORC-138@91d8305e4830 "the coder's denied push paths: a standalone fact, the tokens' model (SPEC-32) holds deniedPaths")
(not-modelled ORC-309@d8a971895076 "that the coder has the quality engineer make a fix under .github/: the fix that ORC-152 and ORC-175 have it do")
(not-modelled ORC-307@28ef5f6f9dce "which acceptance tests the coder runs before it pushes: no step of the review cycle")
(not-modelled ORC-140@44d992246be3 "how the lead passes a coder's question on, and the quality engineer's new head commit to the coder and the reviewer: no step of the cycle")
(not-modelled ORC-150@23e1eae37157 "the effort the lead starts sessions at: no step of the cycle")
(not-modelled ORC-154@3af5d27d9ff0 "when the lead ends its turn: no step of the cycle")
(not-modelled ORC-141@b921bff7e165 "a kind of blocking finding: the situation's findings")
(not-modelled ORC-142@8bf0ba5b84cc "a kind of blocking finding: the situation's findings")
(not-modelled ORC-143@ca5a7e6891cf "the quality engineer's ownership of CI (everything under .github/): no step of the review cycle")
(not-modelled ORC-311@0c14d5567348 "what the quality engineer makes under .github/ and in which order: no step of the review cycle; that it does is ORC-310's clause")
(not-modelled ORC-144@b9008003a00c "which tests the quality engineer runs locally: no step of the review cycle")
(not-modelled ORC-148@cdc72c9a08e0 "what the reviewer reports as a bug: the situation's findings")
(not-modelled ORC-165@e4a9934e5dbc "the requirements engineer's push paths: a standalone fact, the tokens' model (SPEC-32) holds allowedPaths")
(not-modelled ORC-305@d1b24cfc6b09 "into how many parts the lead splits a task: the situation's split")
(not-modelled ORC-303@dbb3156f555e "where the requirements engineer writes a requirement: a standalone fact of its briefing, cannot conflict")
(not-modelled ORC-166@b221b554bb71 "how the requirements engineer treats ARCHITECTURE.md: a standalone fact, cannot conflict")
(not-modelled ORC-312@051c9ef7de46 "what the requirements engineer keeps ARCHITECTURE.md to: a standalone fact, cannot conflict")
(not-modelled ORC-313@16e4ce10f7fb "where the requirements engineer writes a rule or a decision: a standalone fact, cannot conflict")
(not-modelled ORC-167@173d54f7010c "the form of a requirement: a standalone fact, cannot conflict")
(not-modelled ORC-168@98e065235737 "what makes a requirement testable: a standalone fact, cannot conflict")
(not-modelled ORC-169@37f3da9972ac "how the requirements engineer confirms a requirement: a standalone fact, cannot conflict")
(not-modelled ORC-170@e89d848b0033 "when the requirements engineer asks about security: a standalone fact, cannot conflict")
(not-modelled ORC-171@896e77301b55 "the requirements engineer pointing out issues: a standalone fact, cannot conflict")
(not-modelled ORC-172@3b4a5575b18d "the requirements engineer keeping the models in step: a standalone fact, cannot conflict")
(not-modelled ORC-173@b9c1b5b487bc "a missing document: a standalone fact, cannot conflict")
(not-modelled ORC-174@5073dc574afa "what the requirements engineer's final message holds: a standalone fact, cannot conflict")
(not-modelled ORC-197@6041c5d4f073 "the researcher's task and where its results go: no step of the cycle")
(not-modelled ORC-219@10ebda5c0c5c "which example roles switch the mermaid plugin on: a standalone fact of the roles' files, no step of the cycle")
(not-modelled ORC-198@230e0a893af9 "the researcher's push paths: a standalone fact, the tokens' model (SPEC-32) holds allowedPaths")
(not-modelled ORC-199@054afda04d7c "the gist the researcher fetches and follows: a standalone fact, cannot conflict")
(not-modelled ORC-200@6a9fa30491eb "what the researcher reads first: no step of the cycle")
(not-modelled ORC-201@aaa251811597 "how the researcher scopes its question: no step of the cycle")
(not-modelled ORC-202@38b54389c713 "the researcher's plan: no step of the cycle")
(not-modelled ORC-203@16f5c9ab5e31 "which sources the researcher prefers: no step of the cycle")
(not-modelled ORC-204@20062415ac17 "how the researcher validates: no step of the cycle")
(not-modelled ORC-205@51acb798b5f3 "how the researcher cites and checks claims: no step of the cycle")
(not-modelled ORC-206@664135c5da1d "the researcher's web content as data: a standalone fact, cannot conflict")
(not-modelled ORC-208@cd6952e2abd1 "what the reviewer and the lead count as green CI on a researcher's or a PoC engineer's pull request: the situation's ci")
(not-modelled ORC-209@69af5dc048ba "what the researcher's final message holds: no step of the cycle")
(not-modelled ORC-210@8569bad28e29 "what the reviewer counts as blocking on a researcher's pull request: the situation's findings")
(not-modelled ORC-211@9f298265c5d5 "the lead's roles list: a fact of the lead's file")
(not-modelled ORC-240@a1605baee79f "the PoC engineer's task and where its experiments go: no step of the cycle")
(not-modelled ORC-241@4bdf88a7773b "the PoC engineer's push paths: a standalone fact, the tokens' model (SPEC-32) holds allowedPaths")
(not-modelled ORC-314@8b57ae94f2dc "where an experiment's workflow is kept and run, by the PoC engineer or at its request by a quality engineer: no step of the cycle; the throwaway branch is never merged, so the cycle of a pull request never meets it")
(not-modelled ORC-242@985f3d66f4ab "what the PoC engineer reads first: no step of the cycle")
(not-modelled ORC-243@a7b10ece7724 "what the PoC engineer writes down before it experiments: no step of the cycle")
(not-modelled ORC-244@f2943d468903 "how much the PoC engineer builds per assumption: no step of the cycle")
(not-modelled ORC-245@5875fd8a7999 "how the PoC engineer makes an experiment reproducible: no step of the cycle")
(not-modelled ORC-246@e1225ecc381b "the PoC engineer's evidence and verdicts: no step of the cycle")
(not-modelled ORC-247@5c3f78552151 "the PoC engineer's fetched and installed content as data: a standalone fact, cannot conflict")
(not-modelled ORC-248@48303634e368 "the layout of lab/: a standalone fact, cannot conflict")
(not-modelled ORC-249@c8fa3f1aa9ba "what an experiment's directory holds: a standalone fact, cannot conflict")
(not-modelled ORC-291@1c31ae8a44fb "how the PoC engineer resolves lab/ conflicts on a branch: the poc and poc-then-coder outcomes of ORC-107")
(not-modelled ORC-293@a09b38320de9 "what the author does on a trace check red from its renumbering is the report-stuck of ORC-207 and ORC-250 (cannot-fix); the matching change itself: no step of the cycle")
(not-modelled ORC-251@fa08cb407448 "what the PoC engineer's final message holds: no step of the cycle")
(not-modelled ORC-252@eb82edbac3aa "the lead's roles list: a fact of the lead's file")
(not-modelled ORC-256@99d5a77322e3 "where the lead hands a PoC engineer's verdicts: the researcher session that takes them starts as ORC-212's clauses say")
(not-modelled ORC-257@419d211f1498 "what the reviewer counts as blocking on a PoC engineer's pull request: the situation's findings")
(not-modelled ORC-258@aca78ac518b5 "the coder's denied push paths: a standalone fact, the tokens' model (SPEC-32) holds deniedPaths")
(not-modelled ORC-259@e6d16109564d "who reads and pushes lab/: a standalone fact of the roles' files and push paths, cannot conflict")
(not-modelled ORC-260@a3d1cdb73f36 "the researcher's assumption IDs: a standalone fact of the wiki, CI's trace check holds them")
(not-modelled ORC-261@7d4201a51f97 "the assumptions table in research/assumptions.md: a standalone fact of the wiki, CI's trace check holds it")
(not-modelled ORC-262@77d5614f270d "a research page's Feasibility line: a standalone fact of the wiki")
(not-modelled ORC-263@23ff220fb9f0 "how the researcher updates statuses from relayed verdicts: no step of the cycle, after ORC-256's relay")
(not-modelled ORC-264@6d5cad87a91a "an experiment's front matter: a standalone fact of lab/, CI's trace check holds it")
(not-modelled ORC-265@a853c0fc470f "which experiments the lead hands the requirements engineer; that its session starts on the integration branch once they are merged there is ORC-193's clauses")
(not-modelled ORC-266@25ded77e9cfd "how the requirements engineer cites a PoC: a standalone fact of the requirement's text, CI's trace check holds it")
(not-modelled ORC-277@0083ad3859d7 "the coding, researcher and PoC-engineer roles' triggers: a standalone fact of the roles' files; what a message makes the author do is its coder-review and coder-ci steps")
(not-modelled ORC-278@7f19f29387cd "the reviewer role's triggers: a standalone fact of the role's file; what a message makes it do is its look step")
(not-modelled ORC-279@266a4f174b00 "the quality-engineer role's triggers: a standalone fact of the role's file, no step of the review cycle")
(not-modelled ORC-280@b9b22af266e6 "that the roles wait, watch and poll for nothing but end their turn: the coder-ends-turn and end-turn outcomes of the steps; that the lead watches no branch's CI but learns of it from its triggers: the lead-branch-ci step's premise")
(not-modelled ORC-286@fd50137180ed "the lead role's triggers: a standalone fact of the role's file; what a message makes the lead do is its lead-branch-ci step")
(not-modelled ORC-281@2c11b683ffce "what the researcher's and PoC engineer's message after a push holds: no step of the cycle; the lead goes on from it in its lead-status and lead-report steps")
(not-modelled EXM-01@d77e29a4beec "that the example files pass the checks of what is saved: a standalone fact of the files")
; Which roles have a demo.
(not-modelled DEV-78@2e50edb360a6 "a fact of the example coding role's file")
(not-modelled DEV-79@a9cd724b399b "a fact of the example roles' files")
(not-modelled DEV-96@d33b44bb2696 "a fact of the example quality-engineer role's file")
(not-modelled DEV-102@f53e934a6edb "a fact of the example researcher role's file")
(not-modelled DEV-104@2b80190daa66 "a fact of the example PoC-engineer role's file")
