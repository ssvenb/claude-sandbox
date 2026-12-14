; The orchestrator's model (SPEC-36): the orchestrator plugin, its runs, its tools, the delegation service
; and the sessions it starts, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one event of one orchestrator, with what it finds:
;   - a run's start (run.sh or the dashboard's start box): a project's or a project group's, as a role
;     that has the orchestrator plugin enabled for the group or not, the plugin's settings, the
;     delegation service's directory and whether the service answers;
;   - a request on the run's socket: its tool, whether it is of the contract's shape, what it names
;     (the project, the role, the sessions) and, for `wait_sessions`, how the wait goes;
;   - the run's end: whether the user deleted it, whether its host stage went without its exit hook;
;   - the delegation service's start: its directory, another service answering, the runs it had opened.
; "Stop with an error message" is a stop: the run's container does not start (a service: it does not serve).

(sections
  "REQUIREMENTS.md: Plugins › orchestrator"
  "REQUIREMENTS.md: Plugins › orchestrator › Orchestrator runs"
  "REQUIREMENTS.md: Plugins › orchestrator › Tools"
  "REQUIREMENTS.md: Plugins › orchestrator › Delegation service"
  "REQUIREMENTS.md: Plugins › orchestrator › Sessions it starts"
  "SECURITY.md: Plugins › orchestrator")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((e-run-start) (e-request) (e-run-end) (e-service-start)))
(declare-const event Event)
(define-fun starting () Bool (= event e-run-start))
(define-fun req () Bool (= event e-request))
(define-fun ending () Bool (= event e-run-end))
(define-fun svc-start () Bool (= event e-service-start))

; A run's start.
(declare-const from-web Bool)      ; started in the dashboard's start box, not with run.sh
(declare-const as-group Bool)      ; a project group's run (--group), not a project's
(declare-const enabled-set Bool)   ; the role sets groupSettings.<group>.plugins.orchestrator.enabled for the run's group
(declare-const enabled-true Bool)  ; and sets it true
(declare-const settings-bad Bool)  ; maxSessions not a whole number from 1 on, or roles not a list (ORC-160)
(declare-const dir-bad Bool)       ; the service's directory in /tmp is not the user's own, a link or open to others (ORC-87)
(declare-const answers Bool)       ; the delegation service answers
(assert (=> (not enabled-set) (not enabled-true)))
(define-fun orch-role () Bool (and enabled-set enabled-true))
; The start box offers a project pick for no role that has the orchestrator enabled for the group, and
; starts a group's run for such a role alone (WEB-207, WEB-123).
(assert (=> from-web (= as-group orch-role)))
(define-fun orch-start () Bool (and starting as-group orch-role))   ; an orchestrator run starts (ORC-50)
(define-fun goes-on () Bool (and orch-start (not settings-bad) (not dir-bad)))

; A request on the run's socket.
(declare-datatype Tool ((t-group) (t-start) (t-list) (t-read) (t-send) (t-answer) (t-interrupt)
                        (t-stop) (t-resume) (t-delete) (t-wait) (t-none)))
(declare-const tool Tool)          ; t-none: a request that names no tool of ORC-55
(declare-const shape-ok Bool)      ; none of ORC-159's faults
(assert (=> (= tool t-none) (not shape-ok)))
(declare-const branch-given Bool)  ; start_session names a branch
(declare-const branch-ok Bool)     ; it is a branch name (ORC-82)
(declare-const effort-given Bool)  ; start_session names an effort
(declare-const effort-ok Bool)     ; it is one of the five (ORC-85)
(declare-const timeout-given Bool) ; wait_sessions names a timeout
(declare-const timeout-ok Bool)    ; a whole number from 0 to 600 (ORC-101)
(declare-const ids-given Bool)     ; wait_sessions names ids
(assert (=> (not (= tool t-start)) (and (not branch-given) (not effort-given))))
(assert (=> (not (= tool t-wait)) (and (not timeout-given) (not ids-given))))
(assert (=> (not branch-given) branch-ok))
(assert (=> (not effort-given) effort-ok))
(assert (=> (not timeout-given) timeout-ok))
(define-fun start () Bool (and req (= tool t-start)))
(define-fun resume () Bool (and req (= tool t-resume)))
(define-fun delete () Bool (and req (= tool t-delete)))
(define-fun wait () Bool (and req (= tool t-wait)))
(define-fun names-session () Bool
  (or (= tool t-read) (= tool t-send) (= tool t-answer) (= tool t-interrupt) (= tool t-stop)
      (= tool t-resume) (= tool t-delete) (and (= tool t-wait) ids-given)))
(declare-const own Bool)           ; every session it names is one this orchestrator started (its parent)
(assert (=> (not names-session) own))
(declare-const ended Bool)         ; the session resume_session names has ended
(assert (=> (not (= tool t-resume)) (not ended)))
; The project and the role: start_session's, or the resumed session's.
(declare-const in-group Bool)      ; the project is one of the group's
(declare-const role-own Bool)      ; the role is the orchestrator's own
(declare-const role-orch Bool)     ; the role has the orchestrator plugin enabled for the group
(declare-const roles-set Bool)     ; `roles` is set and not empty
(declare-const listed Bool)        ; the role is one of `roles`
(assert (=> (not roles-set) (not listed)))
(assert (=> role-own role-orch))   ; the orchestrator's own role has it enabled for its group
(define-fun role-ok () Bool (and (not role-own) (not role-orch) (or (not roles-set) listed)))
(declare-const full Bool)          ; maxSessions of its sessions run now
(define-fun adds-one () Bool (or start (and resume ended)))    ; what makes one more of them run
(define-fun args-ok () Bool (and shape-ok branch-ok effort-ok timeout-ok own))
(define-fun start-ok () Bool (and start args-ok in-group role-ok (not full)))
(define-fun resume-ok () Bool (and resume args-ok ended in-group role-ok (not full)))
(declare-const with-effort Bool)   ; the resumed session was started with an effort (ORC-86)
(declare-const picked Bool)        ; an effort was picked in its composer since (WEB-216)
(declare-const resumed-orch Bool)  ; the orchestrator run is a resumed one (the same run id)

; How a wait_sessions call goes.
(declare-const changed-at-call Bool) ; a session it waits on changed since the previous answer (ORC-97, ORC-99)
(declare-const within2 Bool)       ; called within 2 s of the last counted answer (ORC-113)
(declare-const between Bool)       ; another of the orchestrator's tools was called since that answer
(declare-const prev-entries Bool)  ; that answer had entries for the sessions it waits on
(declare-datatype First ((f-change) (f-timeout) (f-newer) (f-cancel)))
(declare-const first First)        ; while it blocks, what comes first: a change, its timeout, a newer wait, the agent giving up
(define-fun wait-ok () Bool (and wait args-ok))
(define-fun at112 () Bool (and wait-ok within2 (not between) (not changed-at-call)))
(define-fun blocks () Bool (and wait-ok (not changed-at-call) (not at112)))

; The run's end.
(declare-const deleted Bool)       ; the user deleted the run (WEB-104)
(declare-const host-gone Bool)     ; its host stage went without its exit hook

; The delegation service's start.
(declare-const svc-dir-bad Bool)   ; its directory is not the user's own, or a link (SEC-59)
(declare-const another Bool)       ; another delegation service answers there already (ORC-161)
(declare-const had-run Bool)       ; it had opened a run's socket before it went
(declare-const run-alive Bool)     ; that run's host stage still runs

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome plugin (on off) starting)                       ; the orchestrator plugin, for the run
(outcome run-of (group project) (and starting as-group)) ; whose run starts
(outcome kind (orchestrator) false)                      ; the run is an orchestrator, /workspace empty
(outcome startup (stops) false)                          ; the run stops with an error message before its container starts
(outcome asks (yes no) (and orch-start (not settings-bad)))   ; the plugin asks the service for the run's socket
(outcome mounted (yes) false)                            ; the run's socket directory mounted into the container
(outcome mount-mode (read-only) false)                   ; how it is mounted
(outcome request (refused done) (and req (or start delete (and resume ended)))) ; what the service does with a request
(outcome effect (started restarted deleted none) (and req (or start resume delete))) ; what it does to the sessions
(outcome works-on (given-branch) false)                  ; the started session's branch
(outcome effort (given) false)                           ; the started session's reasoning effort
(outcome resumed-effort (started-with composer) (and resume-ok with-effort))
(outcome lists-earlier (yes) false)                      ; list_sessions holds the sessions started before a resume
(outcome kept (branch-and-pr) false)                     ; what deleting a session leaves
(outcome wait-when (at-once on-change on-timeout on-newer unanswered) wait-ok)
(outcome wait-content (changes previous empty) (and wait-ok (not (and blocks (= first f-cancel)))))
(outcome counted (no) false)                             ; the wait's changes count as answered
(outcome wait-limit (s600) false)                        ; how long a wait naming no timeout lasts at most
(outcome closed-by (plugin service) ending)              ; who closes the run's socket as it ends
(outcome children (keep-running deleted) ending)         ; the sessions the run started, as it ends
(outcome service (serves stops) svc-start)               ; the delegation service as it starts
(outcome old-socket (reopened closed) (and svc-start had-run (not svc-dir-bad) (not another)))

; --- REQUIREMENTS.md: Plugins › orchestrator ------------------------------------------------------------

(clause ORC-01@61116a6d8db6 (and starting (not enabled-set)) (plugin off))
(not-modelled ORC-02@d31d8bae38fa "an overview of the plugin: ORC-50, ORC-55 and ORC-61 state each of its behaviours")
(clause ORC-03@21653cc1ea11 (and starting orch-role) (plugin on))
(clause ORC-03@21653cc1ea11 (and starting enabled-set (not enabled-true)) (plugin off))

; --- › Orchestrator runs ------------------------------------------------------------------------------

(clause ORC-50@265fe6666389 orch-start (kind orchestrator))
(clause ORC-51@00edcf448f08 (and starting (not from-web) as-group) (run-of group))
(clause ORC-74@5799fb96b156 (and starting from-web orch-role) (run-of group))
(clause ORC-157@8f1626fa621a (and starting (not as-group) orch-role) (startup stops))
(not-modelled ORC-52@54f789587042 "which settings configure a group's run: the configuration's model (SPEC-28) holds it")
(not-modelled ORC-53@4edd9e88b914 "which tokens a group's run gets: the tokens' model (SPEC-32) holds it")
(not-modelled ORC-54@39bb4441c3f1 "how a group's run's github-token is minted: TOK-69, in the tokens' model (SPEC-32)")

; --- › Tools ------------------------------------------------------------------------------------------

(not-modelled ORC-55@870475885648 "the list of tools and their arguments: the situation's tool")
(clause ORC-81@24a92460f254 (and start-ok branch-given) (works-on given-branch))
(clause ORC-82@30050e4a4f04 (and start shape-ok branch-given (not branch-ok)) (request refused) (effect none))
(clause ORC-84@028d9289d57e (and start-ok effort-given) (effort given))
(clause ORC-86@8c7ae1e05c15 (and resume-ok with-effort (not picked)) (resumed-effort started-with))
(clause ORC-86@8c7ae1e05c15 (and resume-ok with-effort picked) (resumed-effort composer))
(clause ORC-85@5f57f91f81b1 (and start shape-ok effort-given (not effort-ok)) (request refused) (effect none))
(not-modelled ORC-57@47d85e1e369f "what read_session returns: no outcome of a request's checks")
(clause ORC-94@3951fd4ad2ae (and delete shape-ok own) (request done) (effect deleted))
(clause ORC-95@13a7fbe70add (and delete shape-ok own) (kept branch-and-pr))
(clause ORC-96@395171864cef (and blocks (= first f-change)) (wait-when on-change))
(clause ORC-96@395171864cef (and blocks (= first f-timeout)) (wait-when on-timeout))
(not-modelled ORC-97@fc544a61e310 "what counts as a change: the situation's changed-at-call and first")
(not-modelled ORC-110@6d7c878d551b "where a wait takes a pull request's CI from: no outcome of a request")
(clause ORC-98@11c80d4b296d (and wait-ok changed-at-call) (wait-content changes))
(clause ORC-98@11c80d4b296d (and blocks (= first f-change)) (wait-content changes))
(clause ORC-98@11c80d4b296d (and blocks (= first f-timeout)) (wait-content empty))
(clause ORC-99@f248444bdbaf (and wait-ok changed-at-call) (wait-when at-once))
(clause ORC-158@4a467d1c976e (and blocks (= first f-newer)) (wait-when on-newer) (wait-content empty) (counted no))
(clause ORC-112@5ef7629815f0 (and at112 prev-entries) (wait-when at-once) (wait-content previous))
(clause ORC-112@5ef7629815f0 (and at112 (not prev-entries)) (wait-when at-once) (wait-content empty))
(not-modelled ORC-113@4c195debcfca "what ORC-112's 2 s count from: the situation's within2")
(clause ORC-100@9d5d6c0c1aa5 (and wait-ok (not timeout-given)) (wait-limit s600))
(clause ORC-101@cc544071759b (and wait shape-ok timeout-given (not timeout-ok)) (request refused))
(not-modelled ORC-102@3537d28c209c "how long the agent waits for a tool call's answer: a standalone fact of the agent's MCP set-up")
(clause ORC-108@5e09f4127c23 (and blocks (= first f-cancel)) (wait-when unanswered) (counted no))
(not-modelled ORC-109@6332b5159b28 "the MCP server answering past a cancelled call: a standalone fact, no outcome of a request")
(not-modelled ORC-114@fd1de9642d56 "the plugin's briefing text, a standalone fact")
(not-modelled ORC-115@0a031dad322d "the tool's description text, a standalone fact")
(not-modelled ORC-75@8a3fc6e418e7 "that the tools push nothing to the agent: a standalone fact")

; --- › Delegation service -----------------------------------------------------------------------------

(clause ORC-58@34ad39267e12 (and svc-start (not svc-dir-bad) (not another)) (service serves))
(clause ORC-161@1f0db129098a (and svc-start another) (service stops))
(not-modelled ORC-76@d59fb1167c85 "the driver's unit declaration: the installer's model (SPEC-09) registers it")
(not-modelled ORC-59@44e5dc1561f5 "where the service listens, a standalone fact")
(not-modelled ORC-60@f9605f40da3c "that no run starts the service: a standalone fact, no outcome of a run's start")
(clause ORC-61@06a3ec52965c goes-on (asks yes))
(clause ORC-61@06a3ec52965c (and goes-on answers) (mounted yes))
(clause ORC-62@666b0f03e86f (and ending (not host-gone)) (closed-by plugin))
(clause ORC-77@1b535d2b638f (and ending host-gone) (closed-by service))
(clause ORC-63@e28a6ed6db24 (and orch-start (not answers)) (startup stops))
(clause ORC-160@f2dffa6c15a8 (and orch-start settings-bad) (startup stops))
(clause ORC-64@4cd5473e13b1 (and svc-start had-run (not svc-dir-bad) (not another) run-alive) (old-socket reopened))
(clause ORC-64@4cd5473e13b1 (and svc-start had-run (not svc-dir-bad) (not another) (not run-alive)) (old-socket closed))
(clause ORC-65@7f8b852117dd (and (or start resume) shape-ok own (or (not in-group) (not role-ok))) (request refused) (effect none))
(clause ORC-65@7f8b852117dd (and adds-one args-ok full) (request refused) (effect none))
(clause ORC-65@7f8b852117dd (and req shape-ok names-session (not own)) (request refused) (effect none))
(not-modelled ORC-66@ad4d7f23ea42 "that names and text are data: a standalone fact, no outcome of a request's checks")
(clause ORC-159@cc924524b5ed (and req (not shape-ok)) (request refused) (effect none))

; --- › Sessions it starts -----------------------------------------------------------------------------

(not-modelled ORC-67@aa6f80fd0a10 "the environment the sessions run with: the sessions' model (SPEC-26) runs them")
(not-modelled ORC-68@a932b4a804bb "that they are the session daemon's sessions: a standalone fact")
(not-modelled ORC-78@8fc830afa603 "how the lists show them: a standalone fact of the dashboard and run.sh --list")
(not-modelled ORC-69@e9fb83d00aec "what the web UI lets a person do with them: a standalone fact")
(not-modelled ORC-79@b00f46fc91fe "a race between a person and the orchestrator: no outcome of one request")
(not-modelled ORC-70@6612c85d52b6 "the briefing's first words, a standalone fact")
(clause ORC-71@00a699a85494 (and ending (not deleted)) (children keep-running))
(clause ORC-103@5eeefd1daa47 (and ending deleted) (children deleted))
(clause ORC-72@7d8a31b13e0e (and req (= tool t-list) resumed-orch) (lists-earlier yes))
(clause ORC-80@be2117aed536 resume-ok (request done) (effect restarted))
(clause ORC-80@be2117aed536 (and resume shape-ok own (not ended) in-group role-ok) (effect none))
(clause ORC-73@9c77745e0732 start-ok (request done) (effect started))
(not-modelled ORC-83@157529b20a44 "how the settings form shows `roles`: a standalone fact of the web UI")

; --- SECURITY.md: Plugins › orchestrator ----------------------------------------------------------------

(clause ORC-56@f7c04f0e21f9 (and goes-on answers) (mount-mode read-only))
(clause ORC-87@fe13f971adc1 (and orch-start (not settings-bad) dir-bad) (startup stops) (asks no))
(not-modelled ORC-111@a2166c1f1081 "what a wait wants of the polling service: the polling model (SPEC-31) holds its wants")
(clause SEC-59@a5d646d44625 (and svc-start svc-dir-bad) (service stops))
