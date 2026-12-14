; The orchestrator's model (SPEC-36): the orchestrator plugin, its runs, its tools, the delegation
; service and the sessions it starts, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read. Its example roles have a model of their own (SPEC-37).
;
; A situation is one event of one run whose role may enable the orchestrator plugin for its project
; group: the run's start; one request on the run's socket while it is open (its tool, its arguments
; and what the delegation service finds); the run's end, its host stage gone without asking to close,
; a restart of the delegation service, the run resumed, or the user deleting the run on the dashboard.
; Each event has its own variables; those of the others are false. "Stop the run with an error message"
; is a stop: the run's container does not start. A refused request is answered with an error and does
; nothing (ORC-162).

(sections
  "REQUIREMENTS.md: Plugins › orchestrator"
  "REQUIREMENTS.md: Plugins › orchestrator › Orchestrator runs"
  "REQUIREMENTS.md: Plugins › orchestrator › Tools"
  "REQUIREMENTS.md: Plugins › orchestrator › Delegation service"
  "REQUIREMENTS.md: Plugins › orchestrator › Sessions it starts"
  "SECURITY.md: Plugins › orchestrator")

(declare-datatype Ev ((e-start) (e-request) (e-end) (e-gone) (e-restart) (e-resume) (e-delete-run)))
(declare-const ev Ev)

; --- the situation: the run's start ---------------------------------------------------------------------

(declare-const enabled Bool)       ; the run's role enables the orchestrator plugin for the run's project group
(declare-const group-run Bool)     ; the run is the project group's own run, not a project's
(declare-const cli Bool)           ; run.sh started it (claude-sandbox), else the dashboard's start box
(declare-const group-flag Bool)    ; run.sh was given --group and --role
(declare-const settings-bad Bool)  ; maxSessions not a whole number from 1 on, or roles not a list (ORC-160)
(declare-const custom-dir Bool)    ; $SANDBOX_DELEGATION_DIR names the service's directory
(declare-const dir-unsafe Bool)    ; the service's directory is not the user's own, is a link, or is open to others
(declare-const service-up Bool)    ; the delegation service answers

(define-fun starting () Bool (= ev e-start))
(define-fun unsafe-tmp () Bool (and (not custom-dir) dir-unsafe))
(define-fun up () Bool (and enabled group-run (not settings-bad) (not unsafe-tmp) service-up))

(assert (=> (not starting) (and (not cli) (not group-flag))))
(assert (=> (not cli) (not group-flag)))
; run.sh --group starts the group's own run (CFG-22), as the dashboard's start box does for such a role.
(assert (=> (and starting group-flag) group-run))
; Every later event is of an orchestrator run that went on at its start.
(assert (=> (not starting) up))

; --- the situation: one request on the run's socket -------------------------------------------------------

(declare-datatype Op ((o-group) (o-start) (o-list) (o-read) (o-send) (o-answer) (o-interrupt)
                      (o-stop) (o-resume) (o-delete) (o-wait)))
(declare-const op Op)
(define-fun req () Bool (= ev e-request))
(define-fun is ((o Op)) Bool (and req (= op o)))
(define-fun with-id () Bool
  (and req (not (= op o-group)) (not (= op o-start)) (not (= op o-list)) (not (= op o-wait))))

(declare-const shape-bad Bool)     ; no tool's request, an argument missing or unknown, or one out of its shape (ORC-163)
(declare-const branch-given Bool)  ; start_session names a branch
(declare-const branch-bad Bool)    ; … which is no branch name (ORC-82)
(declare-const effort-given Bool)  ; start_session names an effort
(declare-const effort-bad Bool)    ; … which is none of low, medium, high, xhigh, max (ORC-85)
(declare-const proj-out Bool)      ; the project (a start's, a resumed session's) is not one of the group's
(declare-const role-own Bool)      ; the role is the orchestrator's own
(declare-const role-unknown Bool)  ; the role is not one of roles.json
(declare-const role-unlisted Bool) ; `roles` is set and not empty and does not list the role
(declare-const foreign Bool)       ; a session asked about (id, ids) is not one this orchestrator started
(declare-const target-ended Bool)  ; the session asked about has ended
(declare-const at-limit Bool)      ; maxSessions of its sessions run already
(declare-const q-open Bool)        ; the question answered is still open
(declare-const effort-at-start Bool) ; the resumed session was started with an effort
(declare-const picked-since Bool)  ; an effort was picked in the session's composer since
(declare-const ids-given Bool)     ; wait_sessions names ids
(declare-const timeout-given Bool) ; the request to the service names a timeout
(declare-const timeout-bad Bool)   ; … which is no whole number of seconds from 0 to 600
(declare-const agent-capped Bool)  ; the agent gives an MCP tool call at most L seconds whatever it is told (ORC-159)
(declare-const pending Bool)       ; a session it waits on changed since the last answer that returned it (ORC-97, ORC-99)
(declare-const recent Bool)        ; within 2 s of the last answer that told a change or the timeout's end, no other tool asked since (ORC-112, ORC-113)
; What comes first while a wait blocks: a change, the timeout's end, a newer wait, the agent giving up.
(declare-datatype First ((f-change) (f-timeout) (f-replaced) (f-gone)))
(declare-const first First)

(assert (=> (or branch-given branch-bad effort-given effort-bad) (is o-start)))
(assert (=> branch-bad branch-given))
(assert (=> effort-bad effort-given))
(assert (=> (or proj-out role-own role-unknown role-unlisted) (or (is o-start) (is o-resume))))
(assert (=> role-own (not role-unknown)))
(assert (=> foreign (or with-id (and (is o-wait) ids-given))))
(assert (=> target-ended with-id))
(assert (=> at-limit (or (is o-start) (is o-resume))))
(assert (=> q-open (is o-answer)))
(assert (=> (or effort-at-start picked-since) (is o-resume)))
(assert (=> (or ids-given timeout-given timeout-bad agent-capped pending recent) (is o-wait)))
(assert (=> timeout-bad timeout-given))
(assert (=> agent-capped timeout-given))   ; the tool fills in its capped timeout (ORC-159)
(assert (=> (not (is o-wait)) (= first f-change)))
(assert (=> (not req) (not shape-bad)))
; A resume of a running session starts nothing: only an ended one's project, role and room are checked.
(assert (=> (and (is o-resume) (not target-ended))
            (and (not proj-out) (not role-own) (not role-unknown) (not role-unlisted) (not at-limit))))

(define-fun role-refused () Bool (or role-own role-unknown role-unlisted))
(define-fun refused () Bool
  (and req (or shape-bad branch-bad effort-bad timeout-bad proj-out role-refused foreign at-limit
               (and (= op o-answer) (not q-open)))))
(define-fun ok () Bool (and req (not refused)))
(define-fun ok-is ((o Op)) Bool (and ok (= op o)))
(define-fun blocking () Bool (and (ok-is o-wait) (not pending) (not recent)))

; --- the situation: the run's later events --------------------------------------------------------------

(declare-const host-alive Bool)    ; at a restart of the service: the run's host stage still runs
(assert (=> (not (= ev e-restart)) (not host-alive)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome plugin (runs idle) starting)                        ; the run runs the orchestrator plugin
(outcome orchestrator (yes) false)                           ; the run is an orchestrator
(outcome run-of (group) false)                               ; the driver starts the project group's run
(outcome startup (stops) false)                              ; the run stops with an error message at its start
(outcome connects (no) false)                                ; the run's host stage connects to the service's directory
(outcome socket (opened none closed reopened) (or (and starting enabled) (= ev e-end) (= ev e-gone) (= ev e-restart)))
(outcome mount (read-only) false)                            ; how the run's socket is mounted, at /run/delegation
(outcome starts-service (no) false)                          ; the run starts the delegation service
(outcome request (refused done) req)                         ; what the delegation service does with the request
(outcome effect (none) false)                                ; what a refused request does
(outcome session-branch (given) false)                       ; the branch a started session works on and pushes to
(outcome session-effort (given at-start picked) false)       ; the effort a started or resumed session runs at
(outcome session-env (starters) false)                       ; the environment its sessions run with
(outcome briefing (agent-started) false)                     ; how a started session's briefing opens
(outcome listed (with-parent) false)                         ; how the dashboard and run.sh --list show its sessions
(outcome question (orchestrators) false)                     ; whose answer settles a question
(outcome resumed (yes) false)                                ; an ended session started again
(outcome target (deleted) false)                             ; delete_session's session
(outcome branch-pr (kept) false)                             ; a deleted session's branch and pull request
(outcome read-next (new-and-growing) false)                  ; what read_session returns from `after` and `next`
(outcome wait-when (at-once on-change on-timeout on-replace) (and (ok-is o-wait) (not (= first f-gone))))
(outcome wait-reply (changed previous empty) (and (ok-is o-wait) (not (= first f-gone))))
(outcome counted (kept) false)                               ; a wait's sessions' changes, not counted as answered
(outcome wait-limit (s600) false)                            ; the longest a wait with no timeout waits
(outcome tool-wait (capped) false)                           ; the tool's longest wait for a capped agent
(outcome agent-timeout (no) false)                           ; the agent times out a wait before its answer
(outcome next-calls (unblocked) false)                       ; the server's next calls after a cancelled one
(outcome plugin-code (none) false)                           ; plugin code the service runs for a wait
(outcome polls (waited-projects) false)                      ; what the service wants from the polling service
(outcome sessions (run-on deleted) (or (= ev e-end) (= ev e-gone) (= ev e-delete-run)))
(outcome finds (its-sessions) false)                         ; what a resumed orchestrator lists

; --- REQUIREMENTS.md: Plugins › orchestrator ----------------------------------------------------------

(clause ORC-01@61116a6d8db6 (and starting (not enabled)) (plugin idle))
(not-modelled ORC-02@d31d8bae38fa "an overview of ORC-50, ORC-55 and ORC-61, each modelled itself")
(clause ORC-03@21653cc1ea11 (and starting enabled) (plugin runs))

; --- REQUIREMENTS.md: Plugins › orchestrator › Orchestrator runs --------------------------------------

(clause ORC-50@265fe6666389 (and starting enabled group-run) (orchestrator yes))
(clause ORC-51@3d4b4e22f9ae (and starting cli group-flag enabled) (run-of group))
(clause ORC-157@a8e18f91abd0 (and starting enabled (not group-run)) (startup stops) (connects no) (socket none))
(clause ORC-74@5799fb96b156 (and starting (not cli) enabled) (run-of group))
(not-modelled ORC-52@54f789587042 "which settings configure a group's run: the configuration's model (SPEC-28) holds the settings")
(not-modelled ORC-53@4edd9e88b914 "the run's tokens: the tokens' model (SPEC-32) holds them")
(clause ORC-160@fc71dc8a96fd (and starting enabled group-run settings-bad) (startup stops) (socket none))
(not-modelled ORC-54@dab2e913f50c "the github-token's scope, as TOK-69 and TOK-33 mint it: the tokens' model (SPEC-32) holds them")

; --- REQUIREMENTS.md: Plugins › orchestrator › Tools ----------------------------------------------------

(clause ORC-55@18580f800bf0 ok (request done))
(clause ORC-81@24a92460f254 (and (ok-is o-start) branch-given) (session-branch given))
(clause ORC-82@30050e4a4f04 (and req branch-bad) (request refused))
(clause ORC-84@028d9289d57e (and (ok-is o-start) effort-given) (session-effort given))
(clause ORC-86@8c7ae1e05c15 (and (ok-is o-resume) target-ended effort-at-start (not picked-since)) (session-effort at-start))
(clause ORC-86@8c7ae1e05c15 (and (ok-is o-resume) target-ended effort-at-start picked-since) (session-effort picked))
(clause ORC-85@5f57f91f81b1 (and req effort-bad) (request refused))
(clause ORC-57@db67de654ab2 (ok-is o-read) (read-next new-and-growing))
(clause ORC-94@3951fd4ad2ae (ok-is o-delete) (target deleted))
(clause ORC-95@13a7fbe70add (ok-is o-delete) (branch-pr kept))
(clause ORC-96@392a8f7bd834 (and blocking (= first f-change)) (wait-when on-change))
(clause ORC-96@392a8f7bd834 (and blocking (= first f-timeout)) (wait-when on-timeout))
(not-modelled ORC-97@c451d0b7b065 "what counts as changed: the situation's pending and first = f-change")
(clause ORC-110@6d7c878d551b (ok-is o-wait) (plugin-code none))
(clause ORC-98@b348f34b73ea (and (ok-is o-wait) (or pending (and blocking (= first f-change)))) (wait-reply changed))
(clause ORC-98@b348f34b73ea (and blocking (= first f-timeout)) (wait-reply empty))
(clause ORC-99@d382c1c8fc7c (and (ok-is o-wait) pending) (wait-when at-once))
(clause ORC-112@5ef7629815f0 (and (ok-is o-wait) recent (not pending)) (wait-when at-once) (wait-reply previous))
(not-modelled ORC-113@4c195debcfca "from when ORC-112's 2 s count: the situation's recent")
(clause ORC-158@92d4f90fe3fc (and blocking (= first f-replaced)) (wait-when on-replace) (wait-reply empty) (counted kept))
(clause ORC-100@9d5d6c0c1aa5 (and (ok-is o-wait) (not timeout-given)) (wait-limit s600))
(clause ORC-101@cc544071759b (and req timeout-bad) (request refused))
(clause ORC-102@ed156bc71f4e (ok-is o-wait) (agent-timeout no))
(clause ORC-159@5d119d4d651b (and (is o-wait) agent-capped) (tool-wait capped))
(clause ORC-108@5e09f4127c23 (and blocking (= first f-gone)) (counted kept))
(clause ORC-109@6332b5159b28 (and blocking (= first f-gone)) (next-calls unblocked))
(not-modelled ORC-114@fd1de9642d56 "the briefing's text: no outcome of a request")
(not-modelled ORC-115@0a031dad322d "the tool description's text: no outcome of a request")
(not-modelled ORC-75@8a3fc6e418e7 "a standalone fact: no tool pushes the sessions' changes, so nothing can conflict")

; --- REQUIREMENTS.md: Plugins › orchestrator › Delegation service ---------------------------------------

(not-modelled ORC-58@34ad39267e12 "a standalone fact: how the service runs")
(not-modelled ORC-76@d59fb1167c85 "a standalone fact: the driver's unit, which the installer's model (SPEC-09) installs")
(not-modelled ORC-59@44e5dc1561f5 "a standalone fact: where the service listens; ORC-87 is the run's check of it")
(clause ORC-60@f9605f40da3c starting (starts-service no))
(clause ORC-61@981ceba001ea (and starting up) (socket opened))
(clause ORC-62@666b0f03e86f (= ev e-end) (socket closed))
(clause ORC-77@45eb36fcb27a (= ev e-gone) (socket closed))
(clause ORC-63@ee3a21876011 (and starting enabled group-run (not service-up)) (startup stops) (socket none))
(clause ORC-64@0911f96399d1 (and (= ev e-restart) host-alive) (socket reopened))
(clause ORC-64@0911f96399d1 (and (= ev e-restart) (not host-alive)) (socket closed))
(clause ORC-65@e9d2dd5d9159 (and req proj-out) (request refused))
(clause ORC-65@e9d2dd5d9159 (and req role-refused) (request refused))
(clause ORC-65@e9d2dd5d9159 (and req foreign) (request refused))
(clause ORC-65@e9d2dd5d9159 (and req at-limit) (request refused))
(not-modelled ORC-66@ad4d7f23ea42 "the principle ORC-163 makes testable: names and text are data")
(clause ORC-163@0eca880c65ee (and req shape-bad) (request refused))
(clause ORC-162@f52b719740b1 refused (effect none))

; --- REQUIREMENTS.md: Plugins › orchestrator › Sessions it starts ---------------------------------------

(clause ORC-67@aa6f80fd0a10 (or (ok-is o-start) (and (ok-is o-resume) target-ended)) (session-env starters))
(not-modelled ORC-68@a932b4a804bb "a standalone fact: which daemon holds the sessions")
(clause ORC-78@8fc830afa603 (ok-is o-start) (listed with-parent))
(not-modelled ORC-69@e9fb83d00aec "what the web UI lets a person do with a session: no outcome of this model")
(clause ORC-79@b00f46fc91fe (and (ok-is o-answer) q-open) (question orchestrators))
(clause ORC-161@3fad3eb6fc49 (and (is o-answer) (not q-open)) (request refused))
(clause ORC-70@6612c85d52b6 (ok-is o-start) (briefing agent-started))
(clause ORC-71@37523bcafd28 (or (= ev e-end) (= ev e-gone)) (sessions run-on))
(clause ORC-103@5eeefd1daa47 (= ev e-delete-run) (sessions deleted) (branch-pr kept))
(clause ORC-72@00ec3bf6fa7b (= ev e-resume) (finds its-sessions))
(clause ORC-80@c5c09ee7d6e2 (and (ok-is o-resume) target-ended) (resumed yes))
(clause ORC-73@e01ebc13d88e (and (is o-start) role-refused) (request refused))
(not-modelled ORC-83@157529b20a44 "the settings form's checkboxes: no outcome of a run")

; --- SECURITY.md: Plugins › orchestrator ----------------------------------------------------------------

(clause ORC-56@f7c04f0e21f9 (and starting up) (mount read-only))
(clause ORC-87@fe13f971adc1 (and starting enabled group-run unsafe-tmp) (startup stops) (connects no) (socket none))
(clause ORC-111@a2166c1f1081 blocking (polls waited-projects))

; --- waivers ----------------------------------------------------------------------------------------------

(waive redundancy ORC-73@e01ebc13d88e "the orchestrator's side of ORC-65's role check, kept beside it as the user agreed (its own role never)")
