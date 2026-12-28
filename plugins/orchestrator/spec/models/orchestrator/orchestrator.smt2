; The orchestrator's model (SPEC-36): the orchestrator plugin, its runs, its tools, the delegation service,
; the orchestrator driver behind it and the sessions it starts, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one event of one orchestrator, with what it finds:
;   - a run's start (run.sh or the dashboard's start box): a project's or a project group's (on no project,
;     or on one of the group's projects, ORC-231), as a role
;     that orchestrates the group (the core's `orchestrates`, ORC-222) or not, with the orchestrator
;     plugin switched on for the role and group or not, the plugin's settings, the delegation
;     service's directory, whether the service answers and whether the orchestrator driver is connected to it;
;   - a request of the run's container: its tool, whether it is of the contract's shape, what it names
;     (the project, the role, the sessions), whether the orchestrator driver is there to do it and stays until it
;     has answered (ORC-295) and, for `wait_sessions`, how the wait goes;
;   - the run's end: whether the user deleted it, whether its host stage went without its exit hook;
;   - the delegation service's start: its directory, another service answering, the runs it had opened;
;   - the orchestrator driver's start, or its connection's end: its environment file, whether the delegation
;     service answers, another driver connected to it;
;   - an event the polling service sends the orchestrator driver (POLL-40), for one session of the event's
;     project and one entry of that session's triggers (ORC-269, ORC-270): whether the event's branch is the
;     one the session's run's record works on or its target branch as the record keeps it (a name, the default
;     branch the project's view marks, or none: ORC-284, SET-88), whether it is live, whether the entry is well
;     formed and names the event.
; "Stop with an error message" is a stop: the run's container does not start (a service: it does not serve).

(sections
  "REQUIREMENTS.md: Plugins › orchestrator"
  "REQUIREMENTS.md: Plugins › orchestrator › Orchestrator runs"
  "REQUIREMENTS.md: Plugins › orchestrator › Tools"
  "drivers/orchestrator/spec/REQUIREMENTS.md: Plugins › orchestrator › Delegation service"
  "src/services/delegation/spec/REQUIREMENTS.md: Plugins › orchestrator › Delegation service"
  "REQUIREMENTS.md: Plugins › orchestrator › Sessions it starts"
  "SECURITY.md: Plugins › orchestrator"
  "drivers/orchestrator/spec/SECURITY.md: Plugins › orchestrator"
  "src/services/delegation/spec/SECURITY.md: Plugins › orchestrator")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((e-run-start) (e-request) (e-run-end) (e-service-start) (e-driver-start) (e-deliver)))
(declare-const event Event)
(define-fun starting () Bool (= event e-run-start))
(define-fun req () Bool (= event e-request))
(define-fun ending () Bool (= event e-run-end))
(define-fun svc-start () Bool (= event e-service-start))
(define-fun drv-start () Bool (= event e-driver-start))
(define-fun deliver () Bool (= event e-deliver))

; A run's start.
(declare-const from-web Bool)      ; started in the dashboard's start box, not with run.sh
(declare-const as-group Bool)      ; a project group's run (--group), not a project's
(declare-const enabled-set Bool)   ; the role sets groupSettings.<group>.plugins.orchestrator.enabled for the run's group
(declare-const enabled-true Bool)  ; and sets it true
(declare-const orches Bool)        ; the role's groupSettings.<group>.orchestrates is true (ORC-222)
(declare-const settings-bad Bool)  ; maxSessions not a whole number from 1 on, or roles not a list (ORC-160)
(declare-const impostor Bool)       ; what answers at the service's address does not prove that it is the user's delegation service (ORC-87)
(declare-const answers Bool)       ; the delegation service answers
(declare-const driver-up Bool)     ; an orchestrator driver is connected to the delegation service within 10 s (ORC-296, ORC-297)
(declare-const driver-lost Bool)   ; its connection ends before it has answered the request handed to it (ORC-298)
(declare-const let-go Bool)       ; the service takes the run's requests no longer (ORC-62, ORC-77)
(assert (=> (not (or starting req)) (not driver-up)))
(assert (=> let-go req))
(assert (=> driver-lost (and req driver-up (not let-go))))
(define-fun served () Bool (and driver-up (not driver-lost) (not let-go)))   ; the request is handed to the driver and answered with its answer (ORC-295)
(assert (=> (not enabled-set) (not enabled-true)))
(define-fun plugin-on () Bool (and enabled-set enabled-true))   ; the orchestrator plugin is switched on (ORC-03)
; The web UI's start box offers a project pick for no role that orchestrates the group, and starts a group's
; run for such a role alone.
(assert (=> from-web (= as-group orches)))
;   A group's run may be started on one of the group's projects (`--group --project`, the start box's
;   Repo pick: ORC-231); run.sh's --branch and --base, and how its forge provider answers the
;   run's branch's creation at start (ORC-236).
(declare-const on-project Bool)    ; a group's run started on a project (--project with --group, or a project in the Repo pick)
(declare-const proj-bad Bool)      ; that --project is not one of --group's projects (ORC-233)
(declare-const branch-arg Bool)    ; a branch is given (--branch, or one picked in the start box)
(declare-const base-arg Bool)      ; --base is given
(declare-const run-resumed Bool)   ; the run is resumed (the same run id)
(declare-const fb-none Bool)       ; no plugin enabled for the project provides forge.create-branch (PLG-59)
(declare-const fb-fail Bool)       ; forge.create-branch answers a configuration error or that its provider failed (PLG-60..62)
(assert (=> (not starting) (and (not from-web) (not on-project) (not branch-arg) (not base-arg) (not run-resumed))))
(assert (=> on-project as-group))
(assert (=> proj-bad (and on-project (not from-web))))   ; the Repo pick offers the group's projects alone
(assert (=> from-web (not base-arg)))                    ; the start box has no base
(assert (=> (and from-web as-group branch-arg) on-project))   ; its branch pick only while a project is picked
(assert (=> (or (not on-project) proj-bad) (and (not fb-none) (not fb-fail))))
(assert (=> fb-none (not fb-fail)))
(define-fun on-proj () Bool (and starting on-project (not proj-bad)))   ; started on one of the group's projects (ORC-231)
; The sandbox's own stops of a group's run (ORC-233, ORC-234, ORC-239, ORC-237).
(define-fun group-stop () Bool
  (and starting as-group (or proj-bad (and (not from-web) branch-arg (not on-project)) (and (not from-web) base-arg) fb-fail)))
(define-fun orch-start () Bool (and starting as-group orches))   ; an orchestrator run starts (ORC-50)
(define-fun plugin-start () Bool (and orch-start plugin-on))     ; ... with the orchestrator plugin on
(define-fun goes-on () Bool (and plugin-start (not settings-bad) (not impostor)))

; A request of the run's container.
(declare-datatype Tool ((t-group) (t-start) (t-list) (t-read) (t-send) (t-answer) (t-interrupt)
                        (t-stop) (t-resume) (t-delete) (t-wait) (t-create) (t-merge) (t-none)))
(declare-const tool Tool)          ; t-none: a request that names no tool of ORC-55
(declare-const shape-ok Bool)      ; none of ORC-159's faults
(assert (=> (= tool t-none) (not shape-ok)))
(declare-const branch-given Bool)  ; start_session names a branch
(declare-const branch-ok Bool)     ; it is a branch name (ORC-82)
(declare-const base-given Bool)    ; start_session names a base
(declare-const base-ok Bool)       ; it is a branch name (ORC-82)
(declare-const target-given Bool)  ; start_session names a target
(declare-const target-ok Bool)     ; it is a branch name (ORC-82)
(declare-const effort-given Bool)  ; start_session names an effort
(declare-const effort-ok Bool)     ; it is one of the five (ORC-85)
(declare-const timeout-given Bool) ; wait_sessions names a timeout
(declare-const timeout-ok Bool)    ; a whole number from 0 to 600 (ORC-101)
(declare-const ids-given Bool)     ; wait_sessions names ids
(assert (=> (not (= tool t-start)) (and (not branch-given) (not base-given) (not target-given) (not effort-given))))
(assert (=> (not base-given) base-ok))
(assert (=> (not target-given) target-ok))
(assert (=> (not (= tool t-wait)) (and (not timeout-given) (not ids-given))))
(assert (=> (not branch-given) branch-ok))
(assert (=> (not effort-given) effort-ok))
(assert (=> (not timeout-given) timeout-ok))
(define-fun start () Bool (and req (= tool t-start)))
(define-fun resume () Bool (and req (= tool t-resume)))
(define-fun delete () Bool (and req (= tool t-delete)))
(define-fun wait () Bool (and req (= tool t-wait)))
(define-fun create () Bool (and req (= tool t-create)))
(define-fun merge () Bool (and req (= tool t-merge)))
(define-fun names-ok () Bool (and branch-ok base-ok target-ok))   ; ORC-82's names
(define-fun names-session () Bool
  (or (= tool t-read) (= tool t-send) (= tool t-answer) (= tool t-interrupt) (= tool t-stop)
      (= tool t-resume) (= tool t-delete) (and (= tool t-wait) ids-given)))
(declare-const own Bool)           ; every session it names is one this orchestrator started (its parent), a kept run one whose record names it
(assert (=> (not names-session) own))
(declare-const asking Bool)        ; the session send_message names has an open question (ORC-225)
(assert (=> (not (= tool t-send)) (not asking)))
(declare-const ended Bool)         ; the session resume_session names has ended
(assert (=> (not (= tool t-resume)) (not ended)))
(declare-const kept-run Bool)      ; resume_session names a kept run (SVC-54) by its run id, not a session (ORC-268);
                                   ; `own` then says its record names this orchestrator's run as its parent (SET-83)
(assert (=> (not (= tool t-resume)) (not kept-run)))
(assert (=> kept-run ended))       ; a kept run has no running session
; The project and the role: start_session's, or the resumed session's.
(declare-const in-group Bool)      ; the project is one of the group's
(declare-const role-own Bool)      ; the role is the orchestrator's own
(declare-const role-orch Bool)     ; the role orchestrates the group (ORC-222)
(declare-const roles-set Bool)     ; `roles` is set and not empty
(declare-const listed Bool)        ; the role is one of `roles`
(assert (=> (not roles-set) (not listed)))
(assert (=> role-own role-orch))   ; the orchestrator's own role orchestrates its group
(define-fun role-ok () Bool (and (not role-own) (not role-orch) (or (not roles-set) listed)))
(declare-const full Bool)          ; maxSessions of its sessions run now
(define-fun adds-one () Bool (or start (and resume ended)))    ; what makes one more of them run
(define-fun args-ok () Bool (and shape-ok served names-ok effort-ok timeout-ok own))
(define-fun start-ok () Bool (and start args-ok (not (and branch-given base-given)) in-group role-ok (not full)))
(define-fun resume-ok () Bool (and resume args-ok ended in-group role-ok (not full)))
(declare-const with-effort Bool)   ; the resumed session was started with an effort (ORC-86)
(declare-const picked Bool)        ; an effort was picked in its composer since
(declare-const resumed-orch Bool)  ; the orchestrator run is a resumed one (the same run id)
(declare-const with-bt Bool)       ; the resumed session was started with a base or a target (ORC-179)

; create_branch and merge_pull_request: the project (in-group above), and what its forge provider
; (the one plugin enabled for it that provides the forge operation, PLG-58) answers.
(declare-const forge-ok Bool)      ; the project has a repo and exactly one plugin provides the operation (ORC-184, PLG-59, PLG-60)
(declare-const prov-fails Bool)    ; the provider fails or answers out of shape (ORC-189, PLG-61, PLG-62)
(declare-const br-exists Bool)     ; the provider answers created false: the repo had the integration branch (ORC-182)
(declare-const number-ok Bool)     ; merge_pull_request's number is a whole number from 1 to 2^31-1 (ORC-185)
(declare-const base-int Bool)      ; the pull request's base is the orchestrator's integration branch (ORC-180)
(assert (=> (not (= tool t-merge)) (and number-ok (not base-int))))
(assert (=> (not (= tool t-create)) (not br-exists)))
(assert (=> (not (or (= tool t-create) (= tool t-merge))) (and (not forge-ok) (not prov-fails))))
; Every forge.merge provider fails a merge of a pull request whose base is not the `base` it is handed
; (PLG-64; its provider's to refuse); the orchestrator driver hands it the integration branch (ORC-186).
; ORC-190's refusal rests on that.
(assert (=> (and (= tool t-merge) (not base-int)) prov-fails))
(define-fun gh-asked () Bool (and (or create merge) shape-ok served in-group forge-ok))   ; none of ORC-159, ORC-65, ORC-184, ORC-297, ORC-298 refuses
(define-fun m-ok () Bool (and merge gh-asked number-ok (not prov-fails)))

; How a wait_sessions call goes.
(declare-const changed-at-call Bool) ; a session it waits on changed since the previous answer (ORC-97, ORC-99)
(declare-const within-half-s Bool) ; called within 0.5 s of the last counted answer (ORC-113)
(declare-const between Bool)       ; another of the orchestrator's tools was called since that answer
(declare-const prev-entries Bool)  ; that answer had entries for the sessions it waits on
(declare-datatype First ((f-change) (f-timeout) (f-newer) (f-cancel) (f-trigger)))
(declare-const first First)        ; while it blocks, what comes first: a change, its timeout, a newer wait, the agent giving up,
                                   ; a triggered message sent to the orchestrator's own session (ORC-285)
(define-fun wait-ok () Bool (and wait args-ok))
(define-fun at112 () Bool (and wait-ok within-half-s (not between) (not changed-at-call)))
(define-fun blocks () Bool (and wait-ok (not changed-at-call) (not at112)))

; The run's end.
(declare-const deleted Bool)       ; the user deleted the run
(declare-const host-gone Bool)     ; its host stage went without its exit hook

; The delegation service's start.
(declare-const svc-dir-bad Bool)   ; its directory is not the user's own, or a link (SEC-59)
(declare-const another Bool)       ; its address is in use, by another delegation service say (ORC-161)
(declare-const had-run Bool)       ; it had taken a run's requests before it went
(declare-const run-alive Bool)     ; that run's host stage still runs

; The orchestrator driver's start, or its connection's end (ORC-299..ORC-301).
(declare-const drv-env-bad Bool)   ; the environment file is missing or not sound (INST-91, INST-94)
(declare-const drv-svc Bool)       ; the delegation service answers it
(declare-const drv-other Bool)     ; another orchestrator driver is connected to it already
(assert (=> (not drv-start) (not (or drv-env-bad drv-svc drv-other))))
(assert (=> drv-other drv-svc))    ; it learns of another only from the service

; An event delivered (ORC-272..ORC-276).
(declare-const on-own Bool)        ; the session's run's record works on the event's branch in the event's project (SET-82)
(declare-datatype Target ((tg-none) (tg-named) (tg-default)))
(declare-const target Target)      ; what the record keeps of the run's target branch: nothing (created before SET-88), a name, the default-branch mark
(declare-const on-named Bool)      ; the event's branch is the target branch the record names
(declare-const default-one Bool)   ; the project's view, as last sent (POLL-16), marks exactly one branch as the default branch
(declare-const on-default Bool)    ; the event's branch is that branch
(assert (=> (not (= target tg-named)) (not on-named)))
(assert (=> (not (and (= target tg-default) default-one)) (not on-default)))
(define-fun target-counts () Bool (or (= target tg-named) (and (= target tg-default) default-one)))
(define-fun on-branch () Bool (or on-own on-named on-default))   ; one of the session's branches is the event's (ORC-284)
(declare-const live Bool)          ; the session has not ended
(declare-const bad-entry Bool)     ; the trigger entry is malformed (not an object of exactly a non-empty event and message), or triggers is no list
(declare-const matching Bool)      ; the entry is a trigger whose `event` equals the event's name (ORC-276)
(assert (=> (not deliver) (not (or on-own (not (= target tg-none)) default-one live bad-entry matching))))
(assert (=> bad-entry (not matching)))   ; a malformed entry is no trigger (ORC-275)

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome plugin (on off) starting)                       ; the orchestrator plugin, for the run
(outcome run-of (group project) (and starting as-group (or (not on-project) orches))) ; whose run starts (CFG-24 stops --group --project as a role not orchestrating the group: the configuration model's)
(outcome kind (orchestrator) false)                      ; the run is an orchestrator
(outcome workspace (empty project-repo) (and starting as-group orches (not proj-bad)))   ; what /workspace holds
(outcome config (no-project with-project) (and starting as-group (not proj-bad)))        ; whether the project's settings configure it
(outcome shown (band) false)                             ; where the dashboard shows the run
(outcome resumed-on (kept) false)                        ; a resumed run's project and branch
(outcome branch-ask (yes) false)                         ; the sandbox asks for forge.create-branch of the run's branch before the container starts
(outcome run-branch (local) false)                       ; the run's branch is cut in the container alone
(outcome startup (stops goes) false)                     ; the run stops with an error message before its container starts, or goes on
(outcome plugin-stop (yes no) false)                     ; the orchestrator plugin stops the run
(outcome orch-var (handed none) starting)                ; ORCHESTRATES=1 handed to the run's stages
(outcome mcp (yes no) (and starting (or plugin-on orches) (not (and orches (not as-group)))))   ; the orchestrator MCP server
(outcome asks (yes no) (and starting plugin-on (or (not orches) (and as-group (not settings-bad)))))   ; the plugin asks the service to take the run's requests
(outcome handed (yes no) false)                             ; the request is handed to the orchestrator driver
(outcome handed-again (no) false)                        ; whether another driver gets it once more
(outcome driver (connected retries stops) drv-start)      ; the orchestrator driver as it starts, or as its connection ends
(outcome taken (yes) false)                            ; the service takes the run's requests from its container
(outcome reached-by (own-key) false)                     ; what the container reaches the service with
(outcome request (refused done) (and req (or start delete (and resume ended) create merge))) ; what the service does with a request
(outcome delivered (none) false)                         ; what send_message hands the session (ORC-225)
(outcome effect (started restarted deleted none) (and req (or start resume delete) (not driver-lost))) ; what it does to the sessions
(outcome works-on (given-branch) false)                  ; the started session's branch
(outcome cut-from (given-base) false)                    ; what the started session cuts its branch from
(outcome pr-target (given-target) false)                 ; the started session's run's target branch
(outcome resumed-bt (started-with) false)                ; the resumed session's base and target
(outcome branch-op (created existed none) (and create (not driver-lost)))        ; what create_branch does to the integration branch
(outcome merge-op (answered none) (and merge (not driver-lost)))                 ; merge_pull_request: the provider's merge commit answered, or no merge
(outcome effort (given) false)                           ; the started session's reasoning effort
(outcome resumed-effort (started-with composer) (and resume-ok with-effort))
(outcome lists-earlier (yes) false)                      ; list_sessions holds the sessions started before a resume
(outcome lists-kept (yes) false)                         ; list_sessions holds its kept child runs, marked deleted (ORC-267)
(outcome listed-again (yes) false)                       ; a resumed kept run is in the session list again (ORC-268)
(outcome kept (branch-and-pr) false)                     ; what deleting a session leaves
(outcome wait-when (at-once on-change on-timeout on-newer on-trigger unanswered) wait-ok)
(outcome wait-content (changes previous empty) (and wait-ok (not (and blocks (= first f-cancel)))))
(outcome counted (no) false)                             ; the wait's changes count as answered
(outcome wait-limit (s600) false)                        ; how long a wait naming no timeout lasts at most
(outcome closed-by (plugin service) ending)              ; who ends the taking of the run's requests as it ends
(outcome children (keep-running deleted) ending)         ; the sessions the run started, as it ends
(outcome service (serves stops) svc-start)               ; the delegation service as it starts
(outcome old-run (taken-again dropped) (and svc-start had-run (not svc-dir-bad) (not another)))
(outcome delivery (sent nothing) (and deliver on-branch matching))   ; what the session gets of the event
(outcome sent-when (at-once) false)                      ; when: at once, idle or mid-turn
(outcome copies (once) false)                            ; how often a trigger's message is sent for one event, its own branch its target too
(outcome branches (own-and-target own-alone) deliver)    ; the session's branches the event is matched on (ORC-284)
(outcome resumes (no) false)                             ; whether an ended session is resumed for it
(outcome drop-log (written) false)                       ; the drop logged, without the message's text
(outcome bad-log (warned) false)                         ; a warning naming the role and the entry

; --- REQUIREMENTS.md: Plugins › orchestrator ------------------------------------------------------------

(clause ORC-01@61116a6d8db6 (and starting (not enabled-set)) (plugin off))
(clause ORC-02@71755eaa8f52 (and starting plugin-on orches) (mcp yes))
(clause ORC-03@21653cc1ea11 (and starting plugin-on) (plugin on))
(clause ORC-03@21653cc1ea11 (and starting enabled-set (not enabled-true)) (plugin off))
(clause ORC-222@23dc29d112c7 (and starting orches) (orch-var handed))
(clause ORC-222@23dc29d112c7 (and starting (not orches)) (orch-var none))
(clause ORC-223@1a24640b991b (and starting plugin-on (not orches)) (mcp no) (asks no) (plugin-stop no))
; "refuse nothing": the orchestrator plugin's refusals; the sandbox's own stops of a group's run (group-stop) still apply.
(clause ORC-224@860440c2d038 (and starting as-group orches (not plugin-on)) (kind orchestrator) (mcp no))
(clause ORC-224@860440c2d038 (and starting as-group orches (not plugin-on) (not group-stop)) (startup goes))

; --- › Orchestrator runs ------------------------------------------------------------------------------

(clause ORC-50@caba560f1be2 orch-start (kind orchestrator))
(clause ORC-50@caba560f1be2 (and orch-start (not on-project)) (workspace empty))
(clause ORC-51@9a26dcc4c836 (and starting (not from-web) as-group (or (not on-project) orches)) (run-of group))
(clause ORC-74@66e432c22d33 (and starting from-web orches) (run-of group))
(clause ORC-157@c56c4dc8e466 (and starting (not as-group) orches) (startup stops))
(clause ORC-52@3a553f59d64e (and starting as-group (not on-project)) (config no-project))
(not-modelled ORC-53@54ce46e6db51 "which tokens a group's run gets: the tokens' model (SPEC-32) holds it")
(not-modelled ORC-54@3d55c8c739bb "how a group's run's github-token is minted: the token entry types' models hold it (SPEC-32)")
(clause ORC-231@7184e6fe4c83 on-proj (workspace project-repo) (config with-project))
(clause ORC-232@fd45765ff747 on-proj (run-of group) (shown band))
(clause ORC-233@1a59aa02757e (and starting as-group (not from-web) proj-bad) (startup stops))
(clause ORC-234@c5ad3df6e613 (and starting as-group (not from-web) branch-arg (not on-project)) (startup stops))
(clause ORC-239@56df567ee33e (and starting as-group (not from-web) base-arg) (startup stops))
(clause ORC-235@a0155efb5881 (and on-proj run-resumed) (resumed-on kept))
(clause ORC-236@c67d8c264d48 on-proj (branch-ask yes))
(clause ORC-237@b30311e71005 (and on-proj fb-fail) (startup stops))
(clause ORC-238@fa516d2f03ac (and on-proj fb-none) (run-branch local))

; --- › Tools ------------------------------------------------------------------------------------------

(not-modelled ORC-55@73bbbbd0226d "the list of tools and their arguments: the situation's tool")
(clause ORC-81@4678b8da7fc2 (and start-ok branch-given) (works-on given-branch))
(clause ORC-82@af0824d8080a (and start shape-ok (not names-ok)) (request refused) (effect none))
(clause ORC-176@73c287e8099a (and start-ok base-given) (cut-from given-base))
(clause ORC-177@739b0a08f832 (and start-ok target-given) (pr-target given-target))
(clause ORC-178@39364883577d (and start shape-ok branch-given base-given) (request refused) (effect none))
(clause ORC-179@f3ddf56b0339 (and resume-ok with-bt) (resumed-bt started-with))
(clause ORC-84@028d9289d57e (and start-ok effort-given) (effort given))
(clause ORC-86@dd9d3053b98e (and resume-ok with-effort (not picked)) (resumed-effort started-with))
(clause ORC-86@dd9d3053b98e (and resume-ok with-effort picked) (resumed-effort composer))
(clause ORC-85@5f57f91f81b1 (and start shape-ok effort-given (not effort-ok)) (request refused) (effect none))
(not-modelled ORC-57@47d85e1e369f "what read_session returns: no outcome of a request's checks")
(clause ORC-94@f107c37a02e6 (and delete shape-ok served own) (request done) (effect deleted))
(clause ORC-95@13a7fbe70add (and delete shape-ok served own) (kept branch-and-pr))
(clause ORC-96@31db27428b09 (and blocks (= first f-change)) (wait-when on-change))
(clause ORC-96@31db27428b09 (and blocks (= first f-timeout)) (wait-when on-timeout))
(not-modelled ORC-97@3efa24d5fffd "what counts as a change (status or question, not new events or a pull request's CI): the situation's changed-at-call and first")
(not-modelled ORC-217@8b09769858c4 "what the orchestrator's own send_message, answer_question or resume_session marks as seen: the situation's changed-at-call")
(clause ORC-225@1f4bf418aacb (and req (= tool t-send) shape-ok own asking) (request refused) (delivered none))
(clause ORC-98@6e3a92649886 (and wait-ok changed-at-call) (wait-content changes))
(clause ORC-98@6e3a92649886 (and blocks (= first f-change)) (wait-content changes))
(clause ORC-98@6e3a92649886 (and blocks (= first f-timeout)) (wait-content empty))
(clause ORC-99@f562b2d2bae3 (and wait-ok changed-at-call) (wait-when at-once))
(clause ORC-158@4a467d1c976e (and blocks (= first f-newer)) (wait-when on-newer) (wait-content empty) (counted no))
(clause ORC-285@0f5910409c98 (and blocks (= first f-trigger)) (wait-when on-trigger) (wait-content empty) (counted no))
(clause ORC-112@78f69f852e4a (and at112 prev-entries) (wait-when at-once) (wait-content previous))
(clause ORC-112@78f69f852e4a (and at112 (not prev-entries)) (wait-when at-once) (wait-content empty))
(not-modelled ORC-113@fd0bb085321e "what ORC-112's 0.5 s count from: the situation's within-half-s")
(clause ORC-100@9d5d6c0c1aa5 (and wait-ok (not timeout-given)) (wait-limit s600))
(clause ORC-101@cc544071759b (and wait shape-ok timeout-given (not timeout-ok)) (request refused))
(not-modelled ORC-102@3537d28c209c "how long the agent waits for a tool call's answer: a standalone fact of the agent's MCP set-up")
(clause ORC-108@5e09f4127c23 (and blocks (= first f-cancel)) (wait-when unanswered) (counted no))
(not-modelled ORC-109@6332b5159b28 "the MCP server answering past a cancelled call: a standalone fact, no outcome of a request")
(not-modelled ORC-114@fd1de9642d56 "the plugin's briefing text, a standalone fact")
(not-modelled ORC-115@0a031dad322d "the tool's description text, a standalone fact")
(not-modelled ORC-215@0d9b69f43182 "wording of the plugin's briefing and tool description")
(not-modelled ORC-226@b5a29d010540 "wording of the plugin's briefing and send_message's description")
(not-modelled ORC-75@8a3fc6e418e7 "that the tools push nothing to the agent: a standalone fact")
(not-modelled ORC-180@1500d2410c67 "which branch is an orchestrator's integration branch (the run's branch on the project it was started on, the one the sandbox kept with the run, SET-78, on the others): a definition, the situation's br-exists and base-int")
(clause ORC-181@bdb3d8b7d764 (and create gh-asked (not prov-fails) (not br-exists)) (request done) (branch-op created))
(clause ORC-182@17f45fbccfb6 (and create gh-asked (not prov-fails) br-exists) (request done) (branch-op existed))
(clause ORC-186@dd6b8bb83318 m-ok (request done) (merge-op answered))
(clause ORC-189@ba0aaf29331b (and create gh-asked prov-fails) (request refused) (branch-op none))
(clause ORC-189@ba0aaf29331b (and merge gh-asked number-ok prov-fails) (request refused) (merge-op none))

; --- › Delegation service -----------------------------------------------------------------------------

(clause ORC-58@f2a6a4bfcb86 (and svc-start (not svc-dir-bad) (not another)) (service serves))
(clause ORC-161@a4fa6b8b8f1b (and svc-start another) (service stops))
(not-modelled ORC-76@915ed811015d "that the orchestrator driver runs in a container of the stack and uses the driver interface alone: a standalone fact")
(not-modelled ORC-59@555706288f3f "where the service keeps which runs' requests it takes, a standalone fact")
(not-modelled ORC-60@f9605f40da3c "that no run starts the service: a standalone fact, no outcome of a run's start")
(clause ORC-61@e252d71b5e8b goes-on (asks yes))
(clause ORC-61@e252d71b5e8b (and goes-on answers driver-up) (taken yes))
(clause ORC-62@b3c9655befee (and ending (not host-gone)) (closed-by plugin))
(clause ORC-62@b3c9655befee (and req shape-ok let-go) (request refused) (handed no))
(clause ORC-62@b3c9655befee (and (or start resume delete) shape-ok let-go) (effect none))
(clause ORC-62@b3c9655befee (and create shape-ok let-go) (branch-op none))
(clause ORC-62@b3c9655befee (and merge shape-ok let-go) (merge-op none))
(clause ORC-77@8cf2b222b606 (and ending host-gone) (closed-by service))
(clause ORC-63@76c755c82b73 (and plugin-start (not answers)) (startup stops) (plugin-stop yes))
(clause ORC-160@f2dffa6c15a8 (and plugin-start settings-bad) (startup stops) (plugin-stop yes))
(clause ORC-64@edccc8634aab (and svc-start had-run (not svc-dir-bad) (not another) run-alive) (old-run taken-again))
(clause ORC-64@edccc8634aab (and svc-start had-run (not svc-dir-bad) (not another) (not run-alive)) (old-run dropped))
(clause ORC-65@5a84d936f1b5 (and (or start resume) shape-ok own (or (not in-group) (not role-ok))) (request refused) (effect none))
(clause ORC-65@5a84d936f1b5 (and adds-one args-ok full) (request refused) (effect none))
(clause ORC-65@5a84d936f1b5 (and req shape-ok names-session (not own)) (request refused) (effect none))
(clause ORC-65@5a84d936f1b5 (and create shape-ok (not in-group)) (request refused) (branch-op none))
(clause ORC-65@5a84d936f1b5 (and merge shape-ok (not in-group)) (request refused) (merge-op none))
(not-modelled ORC-66@d73bdb98e3df "that names and text are data: a standalone fact, no outcome of a request's checks")
(clause ORC-159@88ae954b7da1 (and req (not shape-ok)) (request refused) (effect none))
(clause ORC-159@88ae954b7da1 (and create (not shape-ok)) (branch-op none))
(clause ORC-159@88ae954b7da1 (and merge (not shape-ok)) (merge-op none))
(not-modelled ORC-183@1d2e13ba7b79 "where the code for the two tools runs (views.provided, the polling service's actions): a standalone fact, no outcome of a request")
(clause ORC-184@af4768de1111 (and create shape-ok in-group (not forge-ok)) (request refused) (branch-op none))
(clause ORC-184@af4768de1111 (and merge shape-ok in-group (not forge-ok)) (request refused) (merge-op none))
(clause ORC-185@98dd7738cb6e (and merge shape-ok (not number-ok)) (request refused) (merge-op none))
(not-modelled ORC-269@992c6ac4d51d "the shape of a role's triggers setting: a standalone fact; a malformed entry is the situation's bad-entry")
(not-modelled ORC-270@bfcf856e69d4 "which roles.json the triggers are taken from (the session's start or last resume, kept in its run's record): the situation's matching")
(not-modelled ORC-271@eae527ea7937 "which sessions the driver watches and which projects it subscribes to and wants: no outcome of one event; the wants are ORC-111's")
(clause ORC-272@1dcbc044ba1a (and deliver on-branch live matching) (delivery sent) (sent-when at-once) (copies once))
(clause ORC-284@c6d0a991369e (and deliver target-counts) (branches own-and-target))
(clause ORC-284@c6d0a991369e (and deliver (not target-counts)) (branches own-alone))
(not-modelled ORC-273@dedd050c7766 "how a message's placeholders are filled: its text, no outcome of the model")
(clause ORC-274@a39144fcaf63 (and deliver on-branch (not live) matching) (delivery nothing) (resumes no) (drop-log written))
(clause ORC-275@4331845f39ee (and deliver bad-entry) (bad-log warned))
(not-modelled ORC-276@dd10e654d62e "that names are compared for equality alone, with no condition and no plugin code: the situation's matching")
(not-modelled ORC-216@78d4b9607972 "which callers may call the service's ops and the kind a refusal carries: every request of the model is the run's container's, whose refusals are ORC-159's")

(clause ORC-295@2d2a8bde2a02 (and req shape-ok driver-up (not let-go)) (handed yes))
(clause ORC-296@a4f71e6df908 (and goes-on answers (not driver-up)) (startup stops) (plugin-stop yes))
(clause ORC-297@1f9af1fc8c79 (and req shape-ok (not driver-up) (not let-go)) (request refused))
(clause ORC-297@1f9af1fc8c79 (and (or start resume delete) shape-ok (not driver-up) (not let-go)) (effect none))
(clause ORC-297@1f9af1fc8c79 (and create shape-ok (not driver-up) (not let-go)) (branch-op none))
(clause ORC-297@1f9af1fc8c79 (and merge shape-ok (not driver-up) (not let-go)) (merge-op none))
; What a lost driver had done of the request already is open: ORC-298's answer says so, and no outcome of it is decided.
(clause ORC-298@4fbb094f9180 (and req shape-ok driver-lost) (request refused) (handed-again no))
(clause ORC-299@6e1acb749d0e (and drv-start (not drv-env-bad) drv-other) (driver stops))
(clause ORC-300@da87c3ad257f (and drv-start (not drv-env-bad) drv-svc (not drv-other)) (driver connected))
(clause ORC-300@da87c3ad257f (and drv-start (not drv-env-bad) (not drv-svc)) (driver retries))
(clause ORC-301@22118b6cd84f (and drv-start drv-env-bad) (driver stops))

; --- › Sessions it starts -----------------------------------------------------------------------------

(not-modelled ORC-67@aa6f80fd0a10 "the environment the sessions run with: the sessions' model (SPEC-26) runs them")
(not-modelled ORC-68@b739c27c1c3d "that they are the session daemon's sessions: a standalone fact")
(not-modelled ORC-78@8fc830afa603 "how the lists show them: a standalone fact of the dashboard and run.sh --list")
(not-modelled ORC-69@e9fb83d00aec "what the web UI lets a person do with them: a standalone fact")
(not-modelled ORC-79@b00f46fc91fe "a race between a person and the orchestrator: no outcome of one request")
(not-modelled ORC-70@6612c85d52b6 "the briefing's first words, a standalone fact")
(clause ORC-71@00a699a85494 (and ending (not deleted)) (children keep-running))
(clause ORC-103@27e63ef00549 (and ending deleted) (children deleted))
(clause ORC-72@7d8a31b13e0e (and req (= tool t-list) shape-ok served resumed-orch) (lists-earlier yes))
(clause ORC-267@092ceb89f9cf (and req (= tool t-list) shape-ok served) (lists-kept yes))
(clause ORC-80@be2117aed536 (and resume-ok (not kept-run)) (request done) (effect restarted))
(clause ORC-268@a1225a70e719 (and resume-ok kept-run) (request done) (effect restarted) (listed-again yes))
(clause ORC-80@be2117aed536 (and resume shape-ok own (not ended) in-group role-ok) (effect none))
(clause ORC-73@6eaff7c83b2b start-ok (request done) (effect started))
(not-modelled ORC-83@654cd9fab486 "how the settings form shows `roles`: a standalone fact of the web UI")

; --- SECURITY.md: Plugins › orchestrator ----------------------------------------------------------------

(clause ORC-56@52237cf7416f (and goes-on answers driver-up) (reached-by own-key))
(clause ORC-87@cb818a0cc7af (and plugin-start (not settings-bad) impostor) (startup stops) (asks no) (plugin-stop yes))
(not-modelled ORC-111@e3466f4b8478 "which projects the orchestrator driver wants of the polling service (those with a live session that has triggers, none for a wait): the polling model (SPEC-31) holds its wants")
(clause SEC-59@a5d646d44625 (and svc-start svc-dir-bad) (service stops))
(clause ORC-190@c231359463ed (and merge shape-ok (not base-int)) (request refused) (merge-op none))
(waive redundancy ORC-190@c231359463ed "every provider fails a merge whose pull request has another base (PLG-64), so ORC-189 refuses it too; SECURITY.md's rule kept so the two cannot part")
(not-modelled ORC-191@dce4012f6f5a "that no other branch is created, moved, reset or deleted: a standalone fact; ORC-181 and ORC-182 are the only branch the model's requests touch")
(not-modelled ORC-283@d6e6ad765ad1 "how a field's value is inserted into a message (stripped, cut, tagged, noted): its text, no outcome of the model")
(not-modelled ORC-192@30fe76ddb89c "what the answers hold (no token), not whether there is one: a standalone fact")
(not-modelled ORC-302@19a2243ee167 "how the driver learns which run a request is from, and that it alone takes them: a standalone fact, every request of the model being one run's")
