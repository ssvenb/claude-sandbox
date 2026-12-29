; The web UI's sessions' model: the dashboard's start box, its running sessions and projects,
; what the plugins add to a project, a session's chat, its start-up, side chats, layout and lifecycle,
; as clauses "condition over situation variables → outcome values". FORMAL_MODEL.md says how it is read.
;
; A situation is one event of the web UI, with what it finds:
;   - the start box drawn and used: how many roles and project groups there are, whether the picked role
;     orchestrates the picked group, whether a project was picked before such a role, whether
;     the Repo pick names a project (not All), whether the project's branches can be listed;
;   - a project's panel drawn: whether its project group is defined;
;   - the dashboard drawn: whether a project's session or a project group's run is listed, whether a
;     listed group's run was started on a project;
;   - a running session's window: whether its branch is known, whether it has a demo;
;   - a pull request in a project's view: open or merged, on a per-run branch or not, which listed run
;     works on its head branch (as its record keeps it, SET-82), whether a run whose record this machine
;     keeps works on it and whether that record keeps the run's own branch name;
;   - a pull request's Resume clicked: whether its run has a parent run, whether that parent's
;     record is on this machine, whether the run it would resume has a running session;
;   - an ended session's row: its RUN_ID, whether a session of its run runs, whether its record keeps
;     the run's own branch name;
;   - an issue's Resolve: the role that its plugin names, how many roles there are, the user's answer to the role prompt;
;   - the changed-files list and a file's diff (in a tab of its own): the run's container, the file, the window's width;
;   - a model or effort picked in the composer;
;   - the WebSocket of a session's events closed under its tab: whether with the code that says there is no
;     such session, whether the tab is going on to the session it has just resumed;
;   - a session opened, stopped, deleted, its tab closed, resumed, or found at the server's start.

(sections
  "REQUIREMENTS.md: Web UI › Dashboard: starting a session"
  "REQUIREMENTS.md: Web UI › Dashboard: running sessions and projects"
  "REQUIREMENTS.md: Web UI › Dashboard: plugin-provided project content"
  "drivers/web/spec/REQUIREMENTS.md: Web UI › Dashboard: plugin-provided project content"
  "REQUIREMENTS.md: Web UI › Session chat"
  "drivers/web/spec/REQUIREMENTS.md: Web UI › Session chat"
  "REQUIREMENTS.md: Web UI › Session start-up"
  "drivers/web/spec/REQUIREMENTS.md: Web UI › Session start-up"
  "REQUIREMENTS.md: Web UI › Side chats"
  "REQUIREMENTS.md: Web UI › Layout and appearance"
  "REQUIREMENTS.md: Web UI › Session lifecycle")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((e-start-box) (e-panel) (e-board) (e-window) (e-pull) (e-ended-row) (e-resolve)
                         (e-changes) (e-diff) (e-pick) (e-open) (e-stop) (e-delete) (e-close-tab)
                         (e-resume) (e-server-start) (e-early) (e-layout) (e-run-sh-chat) (e-pull-resume)
                         (e-events-closed)))
(declare-const event Event)

; The start box.
(declare-datatype Count ((c-none) (c-one) (c-many)))
(declare-const roles Count)          ; the roles of roles.json
(declare-const groups Count)         ; the project groups settings.json defines
(declare-const picked-orch Bool)     ; the picked role orchestrates the picked group, as the server's RoleInfo says
(declare-const prior-project Bool)   ; a project was picked when the orchestrating role was picked (such as by a panel's +, WEB-34)
(declare-const repo-picked Bool)     ; the Repo pick names one of the group's projects, not All
(declare-const branches-ok Bool)     ; the project's branches can be listed
(declare-const branches-failed Bool) ; the view lists no branches and says that the last call of a source named branches failed
(assert (=> branches-failed (not branches-ok)))
(assert (=> (= roles c-none) (not picked-orch)))
(assert (=> (not picked-orch) (and (not repo-picked) (not prior-project))))
(assert (=> (not (= event e-start-box)) (and (= groups c-many) (not picked-orch) branches-ok)))
(assert (=> (= event e-start-box) (not (= groups c-none))))   ; a start box has a group to pick
(define-fun box () Bool (= event e-start-box))
(declare-const plus-box Bool)        ; the start box was opened by a project's +
(declare-datatype DR ((dr-unset) (dr-held) (dr-missing)))   ; defaultRole: unset, names a role of roles.json, names none
(declare-const default-role DR)
(assert (=> (not box) (not plus-box)))
(assert (=> (= default-role dr-held) (not (= roles c-none))))
(define-fun plus-set () Bool (and plus-box (not (= default-role dr-unset))))   ; + with defaultRole set
(define-fun box-project () Bool (and box (not picked-orch)))  ; a project's session is to start
(define-fun box-orch () Bool (and box picked-orch))           ; the group's run is to start
(define-fun box-branches () Bool (or box-project (and box-orch repo-picked)))  ; a project's branches are offered

; A project's panel.
(declare-const group-defined Bool)   ; the project's file names a group settings.json defines

; The dashboard.
(declare-const sessions-running Bool) ; some project's session runs
(declare-const runs-listed Bool)      ; some project group's run is listed, running or ended
(declare-const run-on-project Bool)   ; a listed group's run was started on a project
(assert (=> run-on-project runs-listed))

; A running session's window.
(declare-const branch-known Bool)    ; the session's branch is known
(declare-const has-demo Bool)        ; the session has a demo

; A pull request in a project's view.
(declare-const merged Bool)          ; merged, else open
(declare-const per-run Bool)         ; on a per-run branch (<prefix>/<date>-<RUN_ID>)
(declare-const running-on Bool)      ; a running session works on its head branch (its run's record's, SET-82)
(declare-const ended-on Bool)        ; a listed ended run, with no running session, works on its head branch (its record's)
(declare-const known-run Bool)       ; a run whose record this machine keeps works on its head branch in its project
(declare-const pr-own-kept Bool)     ; that run's record keeps its own branch name
(assert (=> (not known-run) (not pr-own-kept)))
(define-fun pull () Bool (= event e-pull))
(define-fun no-run-on () Bool (and (not running-on) (not ended-on)))
(define-fun in-list () Bool (and pull (not merged) no-run-on))   ; under its project's pull requests

; A pull request's Resume clicked.
(declare-const has-parent Bool)      ; the pull request's run has a parent run
(declare-const parent-known Bool)    ; that parent run's record is on this machine
(declare-const target-running Bool)  ; the run Resume would resume has a running session
(assert (=> (not has-parent) (not parent-known)))
(define-fun pull-resume () Bool (= event e-pull-resume))

; An ended session's row.
(declare-const has-run-id Bool)
(declare-const run-running Bool)     ; a session of its run runs
(declare-const own-kept Bool)        ; its run's record keeps the run's own branch name

; An issue's Resolve.
(declare-datatype RR ((rr-unset) (rr-held) (rr-missing)))   ; the role that the plugin names for a Resolve: none, one of roles.json, one that is not there
(declare-const resolve-role RR)
(declare-const cancelled Bool)       ; the user cancels the role prompt
(declare-const role-orch Bool)       ; the role it runs as orchestrates the project's group
(define-fun resolve () Bool (= event e-resolve))
(define-fun prompts () Bool (and resolve (= resolve-role rr-unset) (= roles c-many)))
(define-fun has-role () Bool                              ; Resolve has a role to run as
  (and resolve (or (= resolve-role rr-held)
                   (and (= resolve-role rr-unset) (= roles c-one))
                   (and prompts (not cancelled)))))
(define-fun resolves () Bool                              ; Resolve starts something
  (and resolve (not (= resolve-role rr-missing)) (not (and prompts cancelled))))
(assert (=> (not prompts) (not cancelled)))
(assert (=> (= resolve-role rr-held) (not (= roles c-none))))
(assert (=> (not has-role) (not role-orch)))
(assert (=> role-orch group-defined))                     ; orchestrating a group it names, the group is defined

; The changed files and a file's diff.
(declare-const container Bool)       ; the run's container runs
(declare-const binary Bool)          ; the list marks the file binary
(declare-const too-large Bool)       ; the list counts more than 10,000 lines added and removed for it
(declare-const fetch-fails Bool)     ; the diff cannot be fetched
(declare-const wide Bool)            ; the window is at least 1200 px wide
(assert (=> binary (not too-large))) ; a binary file has no line counts
(assert (=> (or binary too-large) (not fetch-fails)))     ; those are not asked of the server
(define-fun diff () Bool (= event e-diff))
(define-fun asked () Bool (and diff (not binary) (not too-large)))

; A model or effort picked in the composer.
(declare-const lists Bool)           ; the session's agent lists models (or effort levels for its model)
(declare-const pick-listed Bool)     ; the pick names one it lists
(assert (=> (not lists) (not pick-listed)))
(define-fun pick () Bool (= event e-pick))

; A session.
(declare-const chat Bool)            ; a chat, else a session started in a terminal (run.sh without --chat)
(declare-const running Bool)         ; it runs
(declare-const code-4404 Bool)       ; its events' WebSocket was closed with 4404: the server does not have it (WEB-349)
(declare-const tab-resumes Bool)     ; its tab is going on to the session it has just resumed
(define-fun events-closed () Bool (= event e-events-closed))
(assert (=> (not events-closed) (not (or code-4404 tab-resumes))))
(assert (=> code-4404 (not running)))
(declare-const transcript Bool)      ; the run's home copy holds the agent's conversation
(declare-const offered Bool)         ; its agent still offers the model it last ran with
(declare-const role-model Bool)      ; its role sets a model for the group
(declare-const mid Bool)             ; stopped mid-turn or mid-question
(declare-const typed Bool)           ; something was typed or picked before its agent was ready
(declare-const has-chat-mjs Bool)    ; the agent has a chat.mjs
(declare-datatype Exit ((x-silent) (x-unreadable) (x-status)))   ; what the holder left: nothing, an empty or unreadable exit file, an exit status
(declare-const exit Exit)
(assert (=> (or (= event e-resume) (= event e-early)) chat))
(assert (=> (= event e-server-start) (not running)))
(assert (=> (or (= event e-stop) (= event e-close-tab)) running))   ; a running session's stop button, a running session's tab
(assert (=> (not (= event e-run-sh-chat)) has-chat-mjs))
(define-fun resume () Bool (= event e-resume))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome group-pick (offered name-shown) box)                     ; the start box's project group pick
(outcome role-pick (offered label-shown) (and box (not (= roles c-none))))
(outcome preselect (first-role default-role) (and box (= roles c-many)))   ; the role the role pick preselects
(outcome project-pick (offered none) box)
(outcome repo-pick (offered) box-orch)                            ; the Repo pick: All and the group's projects
(outcome repo-default (prior-project all) false)                  ; what the Repo pick takes when the role is picked
(outcome group-run-on (project no-project) false)                 ; the project a group's run is started on
(outcome run-branch (new-branch) false)                           ; the branch a group's run is started on
(outcome branch-pick (offered none) box)
(outcome new-branch (offered) false)                              ; New branch among the branch pick's
(outcome default-branch (left-out) false)                         ; the repo's default branch among the branch pick's
(outcome branches-error (said) false)                             ; why the branches cannot be listed
(outcome branches-reason (source-reason) false)                   ; which reason it gives: the failed source's
(outcome starts (group-run project-session nothing) (or box resolves (and resolve (= resolve-role rr-missing))))
(outcome plus (opens-start-box) false)                            ; a panel's + button
(outcome group-error (on-panel) false)                            ; WEB-173's error on the panel
(outcome running-now (shown omitted) (= event e-board))
(outcome band (shown omitted) (= event e-board))
(outcome band-repo (shown) false)                                 ; a run's project and branch on its band window
(outcome branch-heading (shown none) (= event e-window))
(outcome demo-tag (on-heading none) (and (= event e-window) has-demo))
(outcome on-heading (yes) false)                                  ; a pull request on a branch's heading
(outcome on-row (yes) false)                                      ; on an ended run's row
(outcome in-pulls (yes) false)                                    ; under its project's pull requests
(outcome marked (merged-chip ci-status) (and pull (or running-on ended-on)))
(outcome pull-button (resume continue-on-branch) in-list)   ; a listed pull request's Resume or Continue on this branch
(outcome start-from (offered) false)                              ; a listed pull request's Start from this branch
(outcome pull-resumes (top-orchestrator itself last-known open-chat) pull-resume)   ; what its Resume does
(outcome resume-button (yes) false)                               ; on an ended session's row
(outcome asks-role (yes no) (and resolve (not (= resolve-role rr-missing))))
(outcome resolve-error (names-role) false)
(outcome first-message (issue-task issue-task-with-project) false)
(outcome diff-pane (own-tab) false)                              ; where a clicked file's diff is shown
(outcome diff-body (binary-note too-large-note failed-note first-1000-rows) diff)
(outcome diff-layout (side-by-side one-column) (and asked (not fetch-fails)))
(outcome pick-answer (applied refused-400) pick)
(outcome roles-json (unchanged) false)
(outcome dropdown (shown left-out) (= event e-layout))
(outcome events-socket (opened-anew none) events-closed)
(outcome tab-says (no-such-session) (and events-closed code-4404 (not tab-resumes)))
(outcome tab-shows (conversation attach-notice) (and (= event e-open) (or running (not chat))))
(outcome session (keeps-running stopped-listed removed resumed ended-minus-1)
  (or (= event e-stop) (= event e-delete) (= event e-close-tab)
      (and (= event e-server-start) chat (not (= exit x-status)))))
(outcome container-removed (yes) false)
(outcome conversation (restored new) resume)
(outcome branch-back (yes) false)
(outcome told-agent (resume-tag) false)
(outcome early-input (reaches-agent) false)
(outcome model-warning (names-model) false)
(outcome runs-on (role-model agent-default) (and resume (not offered)))
(outcome panels (beside own-tab) (= event e-layout))             ; a panel beside the chat, or in a tab of its own
(outcome side-chats (shown) false)
(outcome run-sh (refused) false)
(outcome web-offers-agent (no) false)

; --- REQUIREMENTS.md: Web UI › Dashboard: starting a session -----------------------------------------------

(not-modelled WEB-27@f7d3ec97f35d "what the home page is: a standalone fact, cannot conflict")
(not-modelled WEB-28@be49bdb50494 "where the start box sits and how a session is started from it: WEB-206..WEB-30 decide its picks")
(not-modelled WEB-206@e9858b59b4cf "the order of the picks: a standalone fact, cannot conflict")
(clause WEB-154@9d9c21bc6a44 (and box (= groups c-many)) (group-pick offered))
(clause WEB-154@9d9c21bc6a44 (and box (= groups c-one)) (group-pick name-shown))
(not-modelled WEB-155@391d7dbbb092 "which projects the project pick lists: a standalone fact, cannot conflict")
(clause WEB-207@81ad09cc9e68 box-orch (project-pick none) (repo-pick offered) (starts group-run))
(clause WEB-207@81ad09cc9e68 (and box-orch repo-picked) (branch-pick offered) (new-branch offered) (default-branch left-out) (group-run-on project))
(clause WEB-207@81ad09cc9e68 (and box-orch (not repo-picked)) (branch-pick none) (group-run-on no-project))
(clause WEB-307@35caf3f0c5f1 (and box-orch prior-project) (repo-default prior-project))
(clause WEB-307@35caf3f0c5f1 (and box-orch (not prior-project)) (repo-default all))
(clause WEB-29@811a34f6ced3 (and box (= roles c-many)) (role-pick offered))
(clause WEB-29@811a34f6ced3 (and box (= roles c-many) (not plus-set)) (preselect first-role))
(clause WEB-310@b84bdfbd5a1d (and box plus-box (= default-role dr-held) (= roles c-many)) (preselect default-role) (role-pick offered))
(clause WEB-311@bf7c60a4dfaf (and box plus-box (= default-role dr-missing) (= roles c-many)) (preselect first-role))
(clause WEB-29@811a34f6ced3 (and box (= roles c-one)) (role-pick label-shown))
(clause WEB-123@92796a06f07a box-project (project-pick offered) (starts project-session))
(clause WEB-30@3675181ebcc8 box-project (branch-pick offered) (new-branch offered) (default-branch left-out))
(not-modelled WEB-148@c1fd4b4c1f3a "how the branch pick is searched: a standalone fact, cannot conflict")
(not-modelled WEB-149@1d40c78e04c4 "the branch pick's order: a standalone fact, cannot conflict")
(not-modelled WEB-150@28a8615cfc52 "a branch's label: a standalone fact, cannot conflict")
(not-modelled WEB-151@d47d05cadacd "a branch's label: a standalone fact, cannot conflict")
(clause WEB-152@1a6ad7cf1b7d (and box-branches (not branches-ok)) (branches-error said) (new-branch offered))
(clause WEB-329@b9104a211bc7 (and box-branches branches-failed) (branches-reason source-reason))

; --- › Dashboard: running sessions and projects ------------------------------------------------------------

(clause WEB-31@a0398d555f27 (and (= event e-board) sessions-running) (running-now shown))
(clause WEB-31@a0398d555f27 (and (= event e-window) branch-known) (branch-heading shown))
(not-modelled WEB-32@73a9d6bcfd1d "what a running session's window shows: a standalone fact, cannot conflict")
(clause WEB-163@6091f506b868 (and pull running-on) (on-heading yes))
(clause WEB-163@6091f506b868 (and pull running-on merged) (marked merged-chip))
(clause WEB-163@6091f506b868 (and pull running-on (not merged)) (marked ci-status))
(clause WEB-229@97017feccd48 (and (= event e-window) has-demo branch-known) (demo-tag on-heading))
(not-modelled WEB-230@e6d6877be21e "the address a demo tag opens: a standalone fact, cannot conflict")
(clause WEB-231@1d4ec5bb33a6 (and (= event e-window) has-demo (not branch-known)) (demo-tag none))
(not-modelled WEB-164@e97206102bfe "an order: a standalone fact, cannot conflict")
(not-modelled WEB-165@9beaf9967d05 "an order: a standalone fact, cannot conflict")
(clause WEB-166@953b93b5ffd2 (and (= event e-window) (not branch-known)) (branch-heading none))
(clause WEB-33@544ceb1759e9 (and (= event e-board) (not sessions-running)) (running-now omitted))
(clause WEB-34@c481720a80ce (and (= event e-panel) group-defined) (plus opens-start-box))
(clause WEB-167@c23afbdc49ef (and (= event e-board) runs-listed) (band shown))
(clause WEB-308@917c3698c26a (and (= event e-board) run-on-project) (band-repo shown))
(not-modelled WEB-345@2772b8f28aa5 "what the chat's header names of a group's run: a standalone fact, cannot conflict")
(not-modelled WEB-168@df4a58e97c26 "how an ended run's window looks, its Resume by its record: a standalone fact, cannot conflict")
(not-modelled WEB-169@bd28be440f73 "an order: a standalone fact, cannot conflict")
(not-modelled WEB-170@a40d2b15e86a "the band's layout: a standalone fact, cannot conflict")
(not-modelled WEB-317@76cf5c0aa1d2 "a session window's height: a standalone fact, cannot conflict")
(not-modelled WEB-318@813744f29a05 "how a window's text that does not fit is cut and where it is shown whole: a standalone fact, cannot conflict")
(not-modelled WEB-319@7153662ebd50 "what a click on a window opens: no outcome of the model, its buttons keep theirs (WEB-102, WEB-294, WEB-168)")
(not-modelled WEB-320@46c69632c1a8 "what a window shows at rest: layout, no outcome of the model")
(not-modelled WEB-321@05710e386f60 "how a window's items are drawn: layout, no outcome of the model")
(not-modelled WEB-322@1b6456c8adc6 "what the extended view shows and when it opens: presentation, no outcome of the model")
(not-modelled WEB-323@87cd056bacb6 "when the extended view closes: presentation, no outcome of the model")
(not-modelled WEB-324@2146d9e76654 "how the role badge is drawn: a standalone fact, cannot conflict")
(not-modelled WEB-325@3fcc313e036d "how the extended view lays out its text: a standalone fact, cannot conflict")
(clause WEB-171@c6231e6b8b5b (and (= event e-board) (not runs-listed)) (band omitted))
(not-modelled WEB-172@83c146153e8a "an order: a standalone fact, cannot conflict")
(clause WEB-173@45889d1f45ec (and (= event e-panel) (not group-defined)) (group-error on-panel))
(not-modelled WEB-174@bddb25e4a53b "where such sessions are listed: a standalone fact, cannot conflict")
(not-modelled WEB-35@08bfe29a35d9 "a feature the web UI does not have: no outcome of the model")
(not-modelled WEB-36@b77742a80475 "which process holds the sessions: no outcome of the model")
(not-modelled WEB-124@04d3b342cdf5 "which sessions are listed: a standalone fact, cannot conflict")
(clause WEB-37@f50b66363a84 (and (= event e-server-start) chat (= exit x-silent)) (session resumed))
(clause WEB-240@cf22e68ecb99 (and (= event e-server-start) (= exit x-unreadable)) (session ended-minus-1))

; --- › Dashboard: plugin-provided project content ----------------------------------------------------------

(not-modelled WEB-38@48e280d9698a "where the page's project content comes from: the polling model's (POLL-13)")
(not-modelled WEB-232@34c621137100 "what the server asks of the polling service: the polling model's (POLL-06)")
(not-modelled WEB-233@37a607f6dc07 "what the server answers for a view: the polling model's")
(not-modelled WEB-234@ed62080020b3 "an order of two steps of a delete: a standalone fact, cannot conflict")
(not-modelled WEB-39@0d699b357188 "a plugin's part drawn from its view: the polling model decides the view")
(not-modelled WEB-41@2525139a5f46 "how an item opens: a standalone fact, cannot conflict")
(not-modelled WEB-125@b64b8473d3ad "how an item's tab is reused: a standalone fact, cannot conflict")
(not-modelled WEB-192@c71c72e6dc22 "what the list shows of a file: a standalone fact, cannot conflict")
(not-modelled WEB-193@c91b02fc1726 "what the list shows of a binary file: a standalone fact, cannot conflict")
(not-modelled WEB-194@f925cd05377c "how often the list is refreshed: a standalone fact, cannot conflict")
(clause WEB-195@9c9ab1028b48 diff (diff-pane own-tab))
(not-modelled WEB-196@285942a36da2 "the base a diff is taken against: a standalone fact, cannot conflict")
(not-modelled WEB-198@080f8ee5bab6 "a diff's context lines: a standalone fact, cannot conflict")
(clause WEB-199@599c8712bc1a (and asked (not fetch-fails) wide) (diff-layout side-by-side))
(clause WEB-200@dd31dd21bc91 (and asked (not fetch-fails) (not wide)) (diff-layout one-column))
(not-modelled WEB-201@168b19e9989b "the diff kept as at the last click: a standalone fact, cannot conflict")
(clause WEB-202@7fbf02b5ca43 (and asked (not fetch-fails)) (diff-body first-1000-rows))
(not-modelled WEB-203@bbdea999d751 "the button for more rows: a standalone fact, cannot conflict")
(clause WEB-204@c6aabc4397c0 (and diff binary) (diff-body binary-note))
(clause WEB-205@a494dc119416 (and diff too-large) (diff-body too-large-note))
(clause WEB-175@844ff9b64ae4 (and asked fetch-fails) (diff-body failed-note))
(clause WEB-161@22b46e5c209a (and pull ended-on) (on-row yes))
(clause WEB-161@22b46e5c209a (and pull ended-on merged) (marked merged-chip))
(clause WEB-161@22b46e5c209a (and pull ended-on (not merged)) (marked ci-status))
(clause WEB-162@e5c85f7aba76 in-list (in-pulls yes))
(clause WEB-274@bf75db3e5db7 (and in-list (not per-run)) (start-from offered))
(clause WEB-44@bb1117dc331a (and in-list known-run pr-own-kept) (pull-button resume))
(clause WEB-316@b9909e759137 (and in-list (or (not known-run) (not pr-own-kept))) (pull-button continue-on-branch))
(clause WEB-312@b58c76c09b08 (and pull-resume (not target-running) has-parent parent-known) (pull-resumes top-orchestrator))
(clause WEB-312@b58c76c09b08 (and pull-resume (not target-running) (not has-parent)) (pull-resumes itself))
(clause WEB-313@323d614fb603 (and pull-resume (not target-running) has-parent (not parent-known)) (pull-resumes last-known))
(not-modelled WEB-314@f10e0525931a "which of several matching runs gets the Resume: a standalone fact, cannot conflict")
(clause WEB-315@06f5d9d7b031 (and pull-resume target-running) (pull-resumes open-chat))
(clause WEB-127@0396a299b3ef (and (= event e-ended-row) has-run-id (not run-running) own-kept) (resume-button yes))
(clause WEB-45@c038d2f67aca (and resolves (not role-orch)) (first-message issue-task))
(clause WEB-176@dbad46985f8e (and resolve (= resolve-role rr-held)) (asks-role no))
(clause WEB-177@5363925859a2 prompts (asks-role yes))
(clause WEB-178@8d5baf3f703a (and prompts cancelled) (starts nothing))
(clause WEB-179@f3ac63b8f47f (and resolve (= resolve-role rr-unset) (not (= roles c-many))) (asks-role no))
(clause WEB-180@0a3d7c1d558c (and resolve (= resolve-role rr-missing)) (starts nothing) (resolve-error names-role))
(clause WEB-181@92cb32584be0 (and resolves role-orch) (starts group-run) (group-run-on project) (run-branch new-branch))
(clause WEB-182@33039db0ff25 (and resolves role-orch) (first-message issue-task-with-project))
(clause WEB-183@8bec7b9dabd6 (and resolves (not role-orch)) (starts project-session))
(not-modelled WEB-292@5bf2ef1f6ae4 "where the web UI learns which groups a role orchestrates (the server's RoleInfo): a standalone fact; the situation's picked-orch and role-orch are what it learns")

; --- › Session chat ----------------------------------------------------------------------------------------

(not-modelled WEB-75@4eb93e5fca2c "the tab a session is shown in: a standalone fact, cannot conflict")
(not-modelled WEB-76@6c9c48c0c655 "what the chat shows: a standalone fact, cannot conflict")
(not-modelled WEB-77@773f25f69157 "how markdown is drawn: a standalone fact, cannot conflict")
(not-modelled WEB-78@4670fba03133 "where the plan is shown: a standalone fact, cannot conflict")
(not-modelled WEB-79@fadde397eec9 "how a question is shown: a standalone fact, cannot conflict")
(not-modelled WEB-80@203019af820a "what the composer offers on /: a standalone fact, cannot conflict")
(clause WEB-213@8069ddfa0884 (and (= event e-layout) lists) (dropdown shown))
(not-modelled WEB-214@6d3c5ee2cf8d "the effort dropdown: WEB-213's clause stands for both dropdowns, the model's lists covering either")
(clause WEB-215@cf4eebcfc5bb (and (= event e-layout) (not lists)) (dropdown left-out))
(clause WEB-216@b50baf24d261 (and pick pick-listed) (pick-answer applied))
(clause WEB-217@ab88096fafe3 pick (roles-json unchanged))
(clause WEB-218@ec909ff8c6a2 (and pick (not pick-listed)) (pick-answer refused-400))
(clause WEB-219@5e22b596c9b8 (and resume (not offered)) (model-warning names-model))
(clause WEB-219@5e22b596c9b8 (and resume (not offered) role-model) (runs-on role-model))
(clause WEB-219@5e22b596c9b8 (and resume (not offered) (not role-model)) (runs-on agent-default))
(not-modelled WEB-82@cd9f22bb8d4e "interrupting the agent: a standalone fact, cannot conflict")
(not-modelled WEB-83@1346932e1b07 "how a session's tab is reused: a standalone fact, cannot conflict")
(not-modelled WEB-282@e8d18e3aa8ba "what a plugin's page part is given: a standalone fact, cannot conflict")
(not-modelled WEB-305@99bcbc336f66 "where a session's enabled plugins come from (its run's, role included): a standalone fact, cannot conflict")
(not-modelled WEB-306@ace74ad7b562 "the converse of WEB-305 for a plugin the run did not start with: a standalone fact, cannot conflict")
(not-modelled WEB-283@60c2d7019caa "where a plugin's page is shown: a standalone fact, cannot conflict")
(not-modelled WEB-284@6e0a67397a93 "how a plugin page's tab is reused: a standalone fact, cannot conflict")
(not-modelled WEB-285@48bea66711eb "what a tab of an unknown session says: a standalone fact, cannot conflict")
(not-modelled WEB-346@67f8e93a249e "what the events' WebSocket carries: a standalone fact, cannot conflict")
(not-modelled WEB-347@b0833f78d17a "the events' WebSocket is kept from looking idle: a standalone fact, cannot conflict")
(not-modelled WEB-348@32941d174b63 "when the server lets go of a closed tab's events: a standalone fact; that the session runs on is WEB-101's clause")
(not-modelled WEB-349@0513d2dcafe7 "with which code the server says that it has no such session: the situation's code-4404")
(not-modelled WEB-350@73b79da1bffd "how many tabs work at once: a standalone fact, cannot conflict")
(clause WEB-351@c48ccb430c83 (and events-closed (not code-4404) running) (events-socket opened-anew))
(clause WEB-351@c48ccb430c83 (and events-closed (not code-4404) (not running)) (events-socket none))
(clause WEB-352@b368589d4297 (and events-closed code-4404) (events-socket none))
(clause WEB-352@b368589d4297 (and events-closed code-4404 (not tab-resumes)) (tab-says no-such-session))
(not-modelled WEB-84@92bb4a751046 "what kind of session the web UI starts: no outcome of the model (a session it starts is a chat)")
(clause WEB-272@2b6f0ce88d77 (and (= event e-open) (not chat)) (tab-shows attach-notice))
(clause WEB-133@d165c4ce77a2 (and (= event e-run-sh-chat) (not has-chat-mjs)) (run-sh refused))
(clause WEB-134@5ce69eaf80c8 (not has-chat-mjs) (web-offers-agent no))
(not-modelled WEB-85@dea48c561264 "what the chat bridge drives: the agents' model's")

; --- › Session start-up ------------------------------------------------------------------------------------

(not-modelled WEB-86@32dc3cd96549 "when the chat is shown: a standalone fact, cannot conflict")
(not-modelled WEB-87@a5a374129b6b "what the boot shows: a standalone fact, cannot conflict")
(not-modelled WEB-333@d5e7042ca6fb "how the chat marks a message the agent has not confirmed: a standalone fact; that it reaches the agent is WEB-88's and the sandbox service's (SBX-44)")
(clause WEB-88@ae0bfed3493a (and (= event e-early) chat) (early-input reaches-agent))

; --- › Side chats ------------------------------------------------------------------------------------------

(not-modelled WEB-89@6ffef93c2b4c "which agents take side chats: the agents' model's; what the page shows of them is a standalone fact")
(not-modelled WEB-90@390c992ee05c "a side chat's tabs: a standalone fact, cannot conflict")
(not-modelled WEB-91@d39f4b192950 "what a side chat is given: a standalone fact, cannot conflict")
(not-modelled WEB-135@1f7057f935cd "a side chat changes nothing: no outcome of the model")
(not-modelled WEB-92@19afb15fd926 "side chats kept with the session: a standalone fact, cannot conflict")

; --- › Layout and appearance -------------------------------------------------------------------------------

(clause WEB-93@d16ce4287e2a (and (= event e-layout) wide) (panels beside))
(not-modelled WEB-94@ccd5f5404ee8 "resizing a panel: a standalone fact, cannot conflict")
(not-modelled WEB-136@c2d1f59ab688 "restoring a panel's width: a standalone fact, cannot conflict")
(not-modelled WEB-95@3c0c90008997 "putting a panel away: a standalone fact, cannot conflict")
(not-modelled WEB-273@ee724b2deffb "the button that brings a panel back: a standalone fact, cannot conflict")
(not-modelled WEB-96@9fddcb2c53f2 "what the browser remembers: a standalone fact, cannot conflict")
(clause WEB-97@9e14993b2f64 (and (= event e-layout) (not wide)) (panels own-tab))
(not-modelled WEB-287@5207eb877f8a "how a panel's own tab is laid out: a standalone fact, cannot conflict")
(not-modelled WEB-288@893d14e88cb2 "nothing over the chat: a summary of WEB-195, WEB-97 and WEB-283, whose clauses and marks decide each")
(not-modelled WEB-98@5e00d353c7be "the theme: WEB-98 and WEB-137 each cover a state of the switch, no other outcome")
(not-modelled WEB-137@2190b5e5c6b1 "the theme: WEB-98 and WEB-137 each cover a state of the switch, no other outcome")
(not-modelled WEB-99@6eabf36ac930 "the pages' width: a standalone fact, cannot conflict")
(not-modelled WEB-100@1a3916385959 "Enter on a touch screen: a standalone fact, cannot conflict")

; --- › Session lifecycle -----------------------------------------------------------------------------------

(clause WEB-101@d939d03b2d12 (and (= event e-close-tab) running) (session keeps-running))
(clause WEB-138@5bb16bc3e290 (and (= event e-open) chat running) (tab-shows conversation))
(clause WEB-102@2ae0d8afd555 (= event e-stop) (session stopped-listed) (container-removed yes))
(not-modelled WEB-139@bb24ce2f13d4 "what an ended session's tab says: a standalone fact, cannot conflict")
(not-modelled WEB-103@14b28e9a0658 "a resumed chat carries on: WEB-105's clauses give what comes back, WEB-140 and WEB-141 the rest")
(clause WEB-140@8b11a368aa79 (and resume mid) (told-agent resume-tag))
(clause WEB-141@8d52eab12ddf (and resume typed) (early-input reaches-agent))
(clause WEB-104@a49629770d34 (= event e-delete) (session removed))
(not-modelled WEB-294@f23b777b0490 "which options the delete dialog shows: the web UI's, no outcome of the model")
(not-modelled WEB-295@26fccc552c7f "Cancel leaves everything as it was: no event of the model")
(not-modelled WEB-296@d2aabb2c86e5 "which tidy-ups a delete runs: the web UI's, no outcome of the model")
(not-modelled WEB-297@374e4eea0372 "which tidy-ups a delete asks about: the web UI's, no outcome of the model")
(not-modelled WEB-298@3adbd358ccc9 "the dialog when offers cannot be fetched: a standalone fact, cannot conflict")
(not-modelled WEB-299@81bf278ce193 "how notices are drawn: a standalone fact, cannot conflict")
(not-modelled WEB-278@e7a9fe43d0af "a spinner while Stop or Delete runs: a standalone fact, cannot conflict")
(clause WEB-105@adf4d5cda6b0 resume (branch-back yes))
(clause WEB-105@adf4d5cda6b0 (and resume transcript) (conversation restored))
(not-modelled WEB-106@b4505d7976dc "where the transcript lives: the agent service keeps it: a standalone fact")
(clause WEB-107@8655b1e76bb7 (and resume (not transcript)) (conversation new) (branch-back yes))
