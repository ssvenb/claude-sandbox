; The polling model (SPEC-31): the polling service, the plugin interface's host side (register,
; sources, events functions, actions, filters, declarations, the provider interface, no bash host side) and the
; workspace mirror, as clauses "condition over situation variables → outcome values". FORMAL_MODEL.md says how it is read.
;
; A situation is one event: a run's start (the sandbox's run, whichever driver started it: its
; plugins loaded, its host stages, its mirror, its end), or, in the polling service, a project's
; catalog, a source's call, a client's request, the composition of a view, the schedule of a source,
; a change or the loss of a project's file, a time with no client, the service's own start; the
; driver asking for a provided operation on a project (views.provided); or a page asking the web UI server for a page command. Each event has its own variables; those of the
; others are false. "Stop the run with an error message" is a stop: nothing after it happens.

(sections
  "REQUIREMENTS.md: Workspace mirror"
  "REQUIREMENTS.md: Polling service"
  "REQUIREMENTS.md: Plugins › The plugin interface"
  "REQUIREMENTS.md: Plugins › The plugin interface › The provider interface"
  "REQUIREMENTS.md: Plugins › The plugin interface › No bash host side"
  "SECURITY.md: Polling service")

(declare-datatype Ev ((e-run) (e-catalog) (e-call) (e-request) (e-compose) (e-schedule)
                      (e-change) (e-gone) (e-start) (e-page) (e-provided)))
(declare-const ev Ev)
(define-fun in-run () Bool (= ev e-run))
(define-fun in-cat () Bool (= ev e-catalog))
(define-fun in-call () Bool (= ev e-call))
(define-fun in-req () Bool (= ev e-request))
(define-fun in-compose () Bool (= ev e-compose))
(define-fun in-sched () Bool (= ev e-schedule))
(define-fun in-page () Bool (= ev e-page))
(define-fun in-prov () Bool (= ev e-provided))

; --- the situation: loading the plugins (a run's start, a project's catalog) -----------------------------

(declare-const has-bash Bool)      ; a plugin enabled for the run or the project has a host.sh or a web.sh
(declare-const reg-exc Bool)       ; a plugin's register(api) raises an exception of its own
(declare-const bad-interval Bool)  ; a source's interval is not a whole number of seconds from 2 to 3600
(declare-const bad-timeout Bool)   ; a source's timeout is not a whole number of seconds from 1 to 120
(declare-const unknown-op Bool)    ; a plugin provides (api.provide) an operation, or attaches an events function (api.events)
                                   ; to a source, that its manifest does not declare (or a source it does not register)
(define-fun loading () Bool (or in-run in-cat))
; A bad interval or timeout, or an undeclared operation or events source, makes register raise (PLG-24, PLG-26, PLG-57):
; the model reads them as its exceptions.
(define-fun raises () Bool (or reg-exc bad-interval bad-timeout unknown-op))
(assert (=> (not loading) (not (or has-bash reg-exc bad-interval bad-timeout unknown-op))))
; Enabled plugins are resolved, a host.sh or web.sh refused, before any register(api) is called.
(assert (=> has-bash (not raises)))

; --- the situation: a run ---------------------------------------------------------------------------------

(declare-const hook-fails Bool)    ; a plugin.py's host hook raises or calls die
(declare-const asks Bool)          ; a plugin's host stage asks for a mirror (one or more)
(declare-const resumed Bool)       ; the run is resumed (--resume)
(declare-const existing Bool)      ; a directory under ~/.agent-workspaces ends in the run's -<RUN_ID>
(declare-const empty-fails Bool)   ; that directory cannot be emptied
(declare-const sigkill Bool)       ; the run's job is killed (SBX-05, or by hand): no on_exit hook runs
(declare-const remove-fails Bool)  ; the mirror cannot be removed in full when the container is gone
(declare-const orphan Bool)        ; at the run's start, a mirror of a run with no running session in the session daemon of the same HOME exists
(declare-const orphan-fails Bool)  ; that mirror cannot be removed in full
(assert (=> (not in-run)
  (not (or hook-fails asks resumed existing empty-fails sigkill remove-fails orphan orphan-fails))))
(define-fun staged () Bool (and in-run (not has-bash) (not raises)))   ; its host stages start
(assert (=> (not resumed) (not existing)))     ; a new run's RUN_ID is new
(assert (=> empty-fails (and staged asks existing)))
(define-fun reuses () Bool (and staged asks resumed existing))
(define-fun mirrored () Bool (and staged asks (not empty-fails)))      ; the run has its mirror
(assert (=> remove-fails (and mirrored (not sigkill))))
(assert (=> orphan-fails (and staged orphan)))

; --- the situation: a project's catalog ---------------------------------------------------------------------

(declare-const cat-other Bool)     ; it fails otherwise: the configuration cannot be read, no catalog answered
(declare-const cat-long Bool)      ; it runs longer than 30 s
(declare-const cat-big Bool)       ; it answers more than 64 MiB
(declare-const same-reason Bool)   ; the project's previous catalog failed for the same reason
(assert (=> (not in-cat) (not (or cat-other cat-long cat-big same-reason))))
(define-fun cat-fails () Bool (and in-cat (or has-bash cat-other cat-long cat-big)))
(assert (=> same-reason cat-fails))

; --- the situation: a source's call ----------------------------------------------------------------------

(declare-const declares-timeout Bool) ; the source declares a timeout
(declare-const call-fails Bool)    ; the source raises, or its job fails
(declare-const call-long Bool)     ; it runs longer than its timeout
(declare-const call-big Bool)      ; it answers more than 64 MiB
(declare-const no-part Bool)       ; it answers what is no part of a view (PLG-23)
(declare-const no-worker Bool)     ; no job worker of the source runs when its call is due
(declare-const worker-dies Bool)   ; the source's job worker exits or is killed of its own accord under the call
(assert (=> (not in-call) (not (or declares-timeout call-fails call-long call-big no-part no-worker worker-dies))))
(assert (=> worker-dies call-fails))   ; a worker that dies under a call fails it
(define-fun call-ok () Bool (and in-call (not call-fails) (not call-long) (not call-big) (not no-part)))
; The source's events function (api.events, PLG-69), after a call that answers.
(declare-const has-events Bool)    ; the source has an events function
(declare-const ev-fails Bool)      ; the events function raises, runs past the source's timeout, or returns no list of events
(declare-const ev-undeclared Bool) ; it returns an event whose name the manifest does not declare for the source
(declare-const has-prev Bool)      ; the polling service has a previous result of the source (kept across a new catalog, POLL-41)
(assert (=> (not in-call) (not (or has-events ev-fails ev-undeclared has-prev))))
(assert (=> (or ev-fails ev-undeclared) (and call-ok has-events has-prev)))
; Called after an answer with a previous result alone; with none, a baseline with no events (POLL-41).
(define-fun ev-runs () Bool (and call-ok has-events has-prev))

; --- the situation: a client's request ------------------------------------------------------------------

; hello (the first, with the client's paths), get, subscribe, want, refresh, action, or a line over 1 MiB.
(declare-datatype Op ((o-hello) (o-get) (o-subscribe) (o-want) (o-refresh) (o-action) (o-long)))
(declare-const op Op)
(declare-const paths-differ Bool)  ; hello: the client's SANDBOX_SETTINGS_DIR resolves elsewhere
(declare-const known Bool)         ; the project is one of its projects directory
(declare-const first-ask Bool)     ; no client asked about the project before
(declare-const bad-plugin Bool)    ; it names a plugin not enabled for the project
(declare-const bad-name Bool)      ; it names a source or an action the plugin did not register
(declare-const arg-long Bool)      ; an action's argument is longer than 64 KiB
(declare-const late Bool)          ; refresh: the view is still being composed 15 s after its last call ended
(declare-const action-fails Bool)  ; the action raises or says it failed
(declare-const action-long Bool)   ; it runs longer than 30 s
(declare-const action-big Bool)    ; it answers more than 64 MiB
(assert (=> (not in-req) (and (= op o-hello)
  (not (or paths-differ known first-ask bad-plugin bad-name arg-long late action-fails action-long action-big)))))
(define-fun about () Bool (and in-req (not (= op o-hello)) (not (= op o-long))))  ; asks about a project
(assert (=> paths-differ (and in-req (= op o-hello))))
(assert (=> (not about) (not known)))
(assert (=> first-ask known))
(assert (=> (or bad-plugin bad-name) (and known (or (= op o-want) (= op o-refresh) (= op o-action)))))
(assert (=> arg-long (and known (= op o-action))))
(define-fun takes () Bool (and about known (not bad-plugin) (not bad-name) (not arg-long)))
(define-fun action-runs () Bool (and takes (= op o-action)))
(define-fun action-ok () Bool (and action-runs (not action-fails) (not action-long) (not action-big)))
(assert (=> (or action-fails action-long action-big) action-runs))
(assert (=> late (and takes (= op o-refresh))))

; --- the situation: a view's composition ---------------------------------------------------------------

(declare-const cat-in Bool)        ; the project's catalog is in
(declare-const has-sources Bool)   ; its plugins registered sources
(declare-const answered Bool)      ; one of them has answered
(declare-const filter-fails Bool)  ; a plugin's map filter fails or runs longer than 5 s
(declare-const both-status Bool)   ; a plugin declares on_status and a source of it returns one too
(assert (=> (not in-compose) (not (or cat-in has-sources answered filter-fails both-status))))
(assert (=> (not cat-in) (not (or has-sources filter-fails both-status))))
(assert (=> answered has-sources))
(assert (=> both-status answered))

; --- the situation: a source's schedule ----------------------------------------------------------------

(declare-const own Int)            ; the source's own interval (s)
(declare-const want-made Bool)     ; a client wanted the project naming this source (POLL-06)
(declare-const want-interval Bool) ; that want names an interval
(declare-const named Int)          ; the interval it names (s)
(declare-const conn-open Bool)     ; that client's connection is open
(assert (=> in-sched (and (<= 2 own) (<= own 3600))))  ; a loaded source's interval (PLG-24)
(assert (=> (not in-sched) (and (= own 2) (not want-made) (not conn-open))))
(assert (=> (not want-made) (and (not want-interval) (not conn-open))))
(assert (=> (not want-interval) (= named 0)))
(define-fun taken () Int (ite (< named 2) 2 (ite (> named 3600) 3600 named)))   ; POLL-08's
(define-fun wanted-sooner () Bool (and in-sched want-made conn-open want-interval (< taken own)))

; --- the situation: the rest of the polling service, and a page command --------------------------------

(declare-const addr-bad Bool)      ; its address is not a loopback address, or is in use
(assert (=> (not (= ev e-start)) (not addr-bad)))
(declare-const has-mirror Bool)    ; the run has a mirror on this machine
(declare-const declared Bool)      ; the plugin declared the page command asked for
(declare-const arg-ok Bool)        ; an argument given where its argv ends in {arg}, none where it does not
(declare-const page-long Bool)     ; the command runs longer than 20 s
(declare-const prints-json Bool)   ; it starts and prints JSON
(assert (=> (not in-page) (not (or has-mirror declared arg-ok page-long prints-json))))
(define-fun page-runs () Bool (and in-page has-mirror declared arg-ok))
(assert (=> (not page-runs) (not (or page-long prints-json))))

; --- the situation: the driver asks for a provided operation (views.provided) ----------------------------

; How many plugins enabled for the project (its configuration without a role) provide the operation.
(declare-datatype Providers ((pv-none) (pv-one) (pv-more)))
(declare-const providers Providers)
(declare-const prov-fails Bool)    ; the provider raises, says it failed, or is killed at its timeout
(declare-const prov-shape Bool)    ; its answer lacks a declared field or has one of another type
(assert (=> (not in-prov) (and (= providers pv-none) (not prov-fails) (not prov-shape))))
(assert (=> (or prov-fails prov-shape) (= providers pv-one)))
(assert (=> prov-fails (not prov-shape)))   ; a failed provider answers nothing to check

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

; Loading and the run.
(outcome run-stops (yes) false)
(outcome names-plugin (yes) false)          ; the error message names the plugin and the exception's message
(outcome names-file (yes) false)            ; the error names the host.sh or web.sh
(outcome names-source (yes) false)          ; register's exception names the plugin and the source
(outcome mirror (made reused none) staged)
(outcome mirrors (one none) staged)
(outcome emptied (yes) false)
(outcome mirror-volume (handed) false)
(outcome removed (yes) (and mirrored (not sigkill)))
(outcome orphans (removed) (and staged orphan))
(outcome sudo-hint (said) false)
; The catalog.
(outcome catalog (fails) false)
(outcome log (written nothing) cat-fails)
(outcome cat-note (named) false)
(outcome retry (later) false)
(outcome plugin-parts (left-out) false)
(outcome reg-note (named) false)
(outcome others (shown) false)
; Calls (a catalog, a source's, an action's).
(outcome runs-in (worker own-job) false)    ; a source's call: its source's job worker; a catalog, an action: a job of its own
(outcome worker (started) false)            ; a new job worker of the source is started for the call
(outcome next-call (fresh-worker) false)    ; the source's next call goes to a new job worker
(outcome other-workers (untouched) false)   ; a timeout kills no other source's job worker
(outcome old-workers (drained) false)       ; the old catalog's workers end once their running calls return
(outcome worker-end (ended) false)          ; the source's job worker is ended with what it started
(outcome timeout (declared thirty) (or in-cat in-call action-runs))
(outcome killed (yes) false)
(outcome result (new kept) in-call)
(outcome call-note (named) false)
(outcome source-status (succeeded failed) in-call)   ; what the view says of the source's last call (POLL-39)
(outcome events-fn (called skipped) (and call-ok has-events))   ; whether the events function is called
(outcome events-sent (each none) (and call-ok has-events))         ; whether the call's events go to the subscribers
(outcome undeclared (dropped-logged) false)  ; an undeclared event: sent to none, written to the log
(outcome ev-note (named) false)              ; the view's note naming the plugin, the source and why
; Requests.
(outcome client (refused) false)
(outcome conn (ended) false)
(outcome polled (from-now stops) false)
(outcome answer (view-now view-after view-as-is verdict refused)
  (and about (not (= op o-want))))
(outcome composing-note (said) false)
(outcome pushes (each-change) false)
(outcome action (done failed) action-runs)
(outcome afterwards (sources-called) false)
(outcome names-which (yes) false)
(outcome serves-on (yes) false)
; The view and the schedule.
(outcome described (no) false)
(outcome filter-items (as-were) false)
(outcome filter-note (named) false)
(outcome status-cmd (declared) false)
(outcome status-note (named) false)
(outcome want (lasts ended) (and in-sched want-made))
(outcome want-seconds (two max) false)
(outcome every (own wanted) in-sched)
(outcome catalog-anew (before-calls) false)
(outcome view (dropped) false)
(outcome subscribers (told-gone) false)
(outcome start (listens refused) (= ev e-start))
(outcome exit-status (one) false)
; Page commands.
(outcome page-cmd (runs none) in-page)
(outcome provided (answered none config-error failed) in-prov)   ; what views.provided answers
(outcome provider-run (one none) in-prov)   ; whether a provider's function is run
(outcome names-op (yes) false)              ; register's exception names the plugin and the operation
(outcome page-answer (json none) in-page)

; --- Workspace mirror -------------------------------------------------------------------------------------

(clause MIR-01@3fd536b4bda1 (and staged asks (not reuses)) (mirror made))
(clause MIR-08@e1fb2769b191 mirrored (mirror-volume handed))
(clause MIR-02@c38376db04f9 (and staged asks) (mirrors one))
(clause MIR-02@c38376db04f9 (and staged (not asks)) (mirror none) (mirrors none))
(clause MIR-03@9d4ff4cc9fdc reuses (mirror reused) (emptied yes))
(clause MIR-10@b897ee863151 (and staged empty-fails) (run-stops yes))
(clause MIR-04@2aeebf5a5c4f (and mirrored (not sigkill)) (removed yes))
(clause MIR-11@3f1ec557e469 (and staged orphan) (orphans removed))
(clause MIR-05@ab43a8cbd728 (or (and staged empty-fails) remove-fails orphan-fails) (sudo-hint said))
(not-modelled MIR-06@0742f48eae21 "where mirrors are (no setting): a standalone fact, no outcome of the model")
(clause MIR-07@acc72b58a698 page-runs (page-cmd runs))
(clause MIR-07@acc72b58a698 (and page-runs (not page-long) prints-json) (page-answer json))
(clause MIR-09@8b413f28c621 (and in-page (not has-mirror)) (page-cmd none) (page-answer none))
(clause MIR-12@fe5b787d4d66 (and page-runs (or page-long (not prints-json))) (page-answer none))
(clause MIR-13@9f098ee6303c (and in-page (or (not declared) (not arg-ok))) (page-cmd none) (page-answer none))

; --- Polling service ---------------------------------------------------------------------------------------

(not-modelled POLL-01@3794371e62d8 "that the service is the user's one daemon in its container, whose ops the driver alone calls: a standalone fact; no client starts it (SVC-08)")
(clause POLL-03@c0f6eeaabae3 (and about first-ask) (polled from-now))
(clause POLL-03@c0f6eeaabae3 (= ev e-gone) (polled stops))
(clause POLL-27@a31a6a2f0f34 (= ev e-gone) (view dropped) (subscribers told-gone))
(not-modelled POLL-04@42c98eed80b0 "which configuration a catalog reads (without a role): the tokens model's configuration of a view (SPEC-32), no outcome here")
(clause POLL-05@5148e8a266a3 (= ev e-change) (catalog-anew before-calls))
(clause POLL-06@3e3378edfbe6 wanted-sooner (every wanted))
(clause POLL-06@3e3378edfbe6 (and in-sched (not wanted-sooner)) (every own))
(clause POLL-07@789f7b855c82 (and in-sched want-made conn-open) (want lasts))
(clause POLL-07@789f7b855c82 (and in-sched want-made (not conn-open)) (want ended))
(clause POLL-08@367b0a9e6e92 (and in-sched want-interval (< named 2)) (want-seconds two))
(clause POLL-08@367b0a9e6e92 (and in-sched want-interval (> named 3600)) (want-seconds max))
(not-modelled POLL-09@6113de57be89 "one call of a source at a time: timing, no outcome of one event")
(clause POLL-10@d6d5ef9c8515 in-call (runs-in worker))
(clause POLL-10@d6d5ef9c8515 (or in-cat action-runs) (runs-in own-job))
(clause POLL-33@095a87bc2410 (and in-call no-worker) (worker started))
(clause POLL-34@cfea09b141df (= ev e-change) (old-workers drained))
(clause POLL-11@632da723e600 (or in-cat action-runs) (timeout thirty))
(clause POLL-11@632da723e600 (or (and in-cat cat-long) (and in-call call-long) (and action-runs action-long)) (killed yes))
(clause POLL-11@632da723e600 (and in-call call-long) (other-workers untouched))
(clause POLL-35@18144f73509b (and in-call (or worker-dies call-long call-big)) (next-call fresh-worker))
(not-modelled POLL-36@01e7facc31f3 "when a job's supervisor looks for what the job or worker left behind, and among which processes: no outcome of the model's events")
(not-modelled POLL-46@8085787e8293 "requests held until the service knows its directories: they are then answered as if they had come then, which is where the model's requests start")
(not-modelled POLL-47@068d65378a32 "a paths job that fails or finds no executor: the service's start, before the model's requests")
(not-modelled POLL-48@ee832b191b8a "how the service learns whether a project is one of its directory: the situation's known; the refusal of one that is not is POLL-25's outcome")
; A schedule with no open want naming the source: its worker ends once its running call has returned.
(clause POLL-37@1d58fc78dc1f (and in-sched (not (and want-made conn-open))) (worker-end ended))
(clause POLL-38@94084166ab1e (= ev e-gone) (worker-end ended))
(clause POLL-12@e38879e97c01 (and in-call (not call-ok)) (result kept) (call-note named))
(clause POLL-39@a34132ff0da7 call-ok (source-status succeeded))
(clause POLL-39@a34132ff0da7 (and in-call (not call-ok)) (source-status failed))
(not-modelled POLL-13@73494562b4b6 "what the view is made of and in which order: no outcome of the model; its failures are PLG-51's and POLL-12's")
(clause POLL-14@ec9bdfa12c08 (and takes (= op o-get)) (answer view-now))
(clause POLL-15@274e1bd9c232 (and in-compose (or (not cat-in) (and has-sources (not answered)))) (described no))
(clause POLL-16@0a4f7713bdd4 (and takes (= op o-subscribe)) (answer view-now) (pushes each-change))
(clause POLL-17@8b53d88d704a (and takes (= op o-refresh) (not late)) (answer view-after))
(clause POLL-29@5a001f74da12 (and takes (= op o-refresh) late) (answer view-as-is) (composing-note said))
(clause POLL-18@0c6680a02ff8 action-runs (answer verdict) (afterwards sources-called))
(clause POLL-18@0c6680a02ff8 action-ok (action done))
(clause POLL-18@0c6680a02ff8 (and action-runs (not action-ok)) (action failed))
(clause POLL-19@bf1869e2c081 (and about (or bad-plugin bad-name)) (answer refused) (names-which yes) (serves-on yes))
(not-modelled POLL-20@d676c7ee71d8 "where views are kept (memory alone): a standalone fact, no outcome of one event")
(not-modelled POLL-21@4a9b38eadc99 "the environment of a catalog, source or action: a standalone fact, no outcome of the model")
(clause POLL-22@5eb3c62de718 paths-differ (client refused) (conn ended))
(clause POLL-26@b0a0851e7351 (and cat-fails (not same-reason)) (log written))
(clause POLL-26@b0a0851e7351 (and cat-fails same-reason) (log nothing))
(clause POLL-30@2dd3d93d8165 cat-fails (cat-note named) (retry later))
(not-modelled POLL-31@7c2f4cc7baf6 "that each catalog, action and source's job worker is a job of the user's executor: SVC-41; where each call runs and what its timeout kills are POLL-10's and POLL-11's outcomes")
(not-modelled POLL-32@e5230eda6dfe "which caller a call runs as: no outcome of the model; what it reaches is the credentials and plugin data services'")
(not-modelled POLL-44@f6cdf5f18928 "what is run as a session's status changes, and what a failure logs: no other requirement decides it, no outcome of the model's events")
(not-modelled POLL-45@4e50781394ff "how a setting's suggestion is worked out: no outcome of the model's events")
(clause POLL-40@9b9b1c6a2d70 ev-runs (events-fn called))
(clause POLL-40@9b9b1c6a2d70 (and ev-runs (not ev-fails)) (events-sent each))
(clause POLL-41@7219d782d257 (and call-ok has-events (not has-prev)) (events-fn skipped) (events-sent none))
(clause POLL-42@a82e35231180 (and ev-runs ev-undeclared (not ev-fails)) (undeclared dropped-logged))
(clause POLL-43@247530b73e16 (and ev-runs ev-fails) (events-sent none) (ev-note named))

; --- Plugins › The plugin interface ----------------------------------------------------------------------

(not-modelled PLG-14@7f1d0b013cf5 "what the sandbox takes of a plugin.py (its registrations alone): a standalone fact")
(clause PLG-16@dfc101130701 (and in-run raises) (run-stops yes) (names-plugin yes))
(clause PLG-17@67790c577bb0 (and in-cat raises) (plugin-parts left-out) (reg-note named) (others shown))
(not-modelled PLG-18@bb99141ec4ac "the order of the host stages: no outcome of the model")
(not-modelled PLG-19@99734e4892ae "the order of after_host_stages: no outcome of the model")
(not-modelled PLG-20@f107c110fdb0 "when on_exit hooks run: the model's MIR-04 is the one it speaks of, its sigkill where none runs")
(not-modelled PLG-41@a7e50b836313 "timing of a signal's exit hooks: no outcome of the model")
(not-modelled PLG-42@dacbeb21479c "timing of the job's and the process's end after a signal: no outcome of the model")
(not-modelled PLG-21@fbc7c246e022 "which helpers a host hook is given: a standalone fact")
(not-modelled PLG-52@995ab1faab58 "that a timed credential may be declared in register(api): a standalone fact; its mints are the credentials service's (CRED-06)")
(not-modelled PLG-53@87b2b989625e "which plugin data helpers hooks, sources and actions are given: a standalone fact")
(not-modelled PLG-70@3cf3396ea1fa "a helper a host hook is given (files mounted into containers): a standalone fact")
(not-modelled PLG-71@596f2af93c4f "a helper a host hook is given (a service's volume mounted), and its refusal of one it was not handed: a standalone fact")
(clause PLG-22@16ee881748c1 (and staged hook-fails) (run-stops yes) (names-plugin yes))
(clause PLG-23@7981a23a5e83 call-ok (result new))
(clause PLG-24@8f2dbe2f3ba4 (and loading bad-interval) (names-source yes))
(clause PLG-25@791ae81b49ce (and in-call declares-timeout) (timeout declared))
(clause PLG-25@791ae81b49ce (and in-call (not declares-timeout)) (timeout thirty))
(clause PLG-26@acfbd49aa3f1 (and loading bad-timeout) (names-source yes))
(not-modelled PLG-27@e33d7696405e "which action a tidy-up runs, with what: the web UI's; the polling service's part is POLL-18's")
(not-modelled PLG-66@05820ad66f3d "where the web UI shows an offer: no outcome of the model")
(not-modelled PLG-28@240894cf4033 "where the web UI shows an action's message: no outcome of the model")
(not-modelled PLG-30@fcbb5affa594 "what a map filter does to items: no outcome of the model")
(not-modelled PLG-31@c37710e381d1 "the filters' order: no outcome of the model")
(not-modelled PLG-68@862703ada368 "where the sandbox takes a plugin's operations and event names from (its manifest): a standalone fact; what an undeclared one does is PLG-57's and POLL-42's")
(not-modelled PLG-69@c4d95b4e4a01 "what api.events registers and what an events function returns: a standalone fact; its calls are POLL-40..POLL-43's")
(not-modelled PLG-67@5b633c4db26b "a registration the plugin API does not offer: a standalone fact, cannot conflict")
(clause PLG-51@e12e602da07e (and in-compose filter-fails) (filter-items as-were) (filter-note named))
(not-modelled PLG-32@217a8f383406 "who runs the declarations (the sandbox service, the polling service): a standalone fact; page commands are MIR-07's")
(clause PLG-40@486f45585d82 (and in-compose both-status) (status-cmd declared) (status-note named))

(not-modelled PLG-63@d6b6c0580531 "what the repository's core code may hold, checked by a test: a standalone fact of the repository")

; --- Plugins › The plugin interface › The provider interface ---------------------------------------------

(not-modelled PLG-55@898b068f4dae "that the core declares no operation, their shapes being their providers' manifests': a standalone fact; a bad shape is PLG-61's")
(not-modelled PLG-56@62114270cf49 "that a plugin may provide and the driver ask without naming each other: a standalone fact; what an ask answers is PLG-58..PLG-62's")
(clause PLG-57@ae03e08ae4e0 (and loading unknown-op) (names-op yes))
(clause PLG-58@d2522a814b82 (and in-prov (= providers pv-one)) (provider-run one))
(clause PLG-58@d2522a814b82 (and in-prov (= providers pv-one) (not prov-fails) (not prov-shape)) (provided answered))
(clause PLG-59@22df1dc9261b (and in-prov (= providers pv-none)) (provided none) (provider-run none))
(clause PLG-60@e20aa02d8570 (and in-prov (= providers pv-more)) (provided config-error) (provider-run none))
(clause PLG-61@94b92037bef8 (and in-prov prov-shape) (provided failed))
(clause PLG-62@66732f5c1cf6 (and in-prov prov-fails) (provided failed))
(not-modelled PLG-64@ff965e294a91 "what a forge.merge provider merges: a provider's duty, the orchestrator's model takes it as an assumption (ORC-190)")
(not-modelled PLG-65@bab7a71d6563 "what a forge.create-branch provider creates: a provider's duty; the github plugin's GH-27 in the tokens' model")

; --- Plugins › The plugin interface › No bash host side ---------------------------------------------------

(not-modelled PLG-37@bd185b68db94 "what the repository's plugins hold: a standalone fact of the repository")
(clause PLG-39@24ed1afe216a (and in-run has-bash) (run-stops yes) (names-file yes))
(clause PLG-50@52c9a44f1bd5 (and in-cat has-bash) (catalog fails) (names-file yes))

; --- SECURITY.md: Polling service ------------------------------------------------------------------------

(clause POLL-23@1e6375007c36 (and (= ev e-start) (not addr-bad)) (start listens))
(clause POLL-23@1e6375007c36 (and (= ev e-start) addr-bad) (start refused) (exit-status one))
(not-modelled POLL-24@3b873850508a "what a container is given: a standalone fact, no outcome of the model")
(clause POLL-25@a1047953a114 (and about (or (not known) bad-plugin bad-name)) (answer refused))
(clause SEC-44@f61affc2f39c (and in-req (= op o-long)) (conn ended))
(clause SEC-45@e8983c497ed4 (and about arg-long) (answer refused))
(clause SEC-46@aae46a896827 (or (and in-cat cat-big) (and in-call call-big) (and action-runs action-big)) (killed yes))
