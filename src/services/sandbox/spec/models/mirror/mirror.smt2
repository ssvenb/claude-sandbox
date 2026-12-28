; The part of the model `polling` of before step 6.1 that is `src/services/sandbox`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Workspace mirror")

(declare-datatype Ev ((e-run) (e-catalog) (e-call) (e-request) (e-compose) (e-schedule)
                      (e-change) (e-gone) (e-start) (e-page) (e-provided)))
(declare-const ev Ev)
(define-fun in-run () Bool (= ev e-run))
(define-fun in-cat () Bool (= ev e-catalog))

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

(declare-const asks Bool)          ; a plugin's host stage asks for a mirror (one or more)
(declare-const resumed Bool)       ; the run is resumed (--resume)
(declare-const existing Bool)      ; a directory under ~/.agent-workspaces ends in the run's -<RUN_ID>
(declare-const empty-fails Bool)   ; that directory cannot be emptied
(declare-const sigkill Bool)       ; the run's job is killed (SBX-05, or by hand): no on_exit hook runs
(declare-const remove-fails Bool)  ; the mirror cannot be removed in full when the container is gone
(declare-const orphan Bool)        ; at the run's start, a mirror of a run with no running session in the session daemon of the same HOME exists
(declare-const orphan-fails Bool)  ; that mirror cannot be removed in full
(define-fun staged () Bool (and in-run (not has-bash) (not raises)))   ; its host stages start
(assert (=> (not resumed) (not existing)))     ; a new run's RUN_ID is new
(assert (=> empty-fails (and staged asks existing)))
(define-fun reuses () Bool (and staged asks resumed existing))
(define-fun mirrored () Bool (and staged asks (not empty-fails)))      ; the run has its mirror
(assert (=> remove-fails (and mirrored (not sigkill))))
(assert (=> orphan-fails (and staged orphan)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

; Loading and the run.
(outcome run-stops (yes) false)
(outcome mirror (made reused none) staged)
(outcome mirrors (one none) staged)
(outcome emptied (yes) false)
(outcome mirror-volume (handed) false)
(outcome removed (yes) (and mirrored (not sigkill)))
(outcome orphans (removed) (and staged orphan))
(outcome sudo-hint (said) false)

; --- Workspace mirror -------------------------------------------------------------------------------------

(clause MIR-01@ef32bf72ee8b (and staged asks (not reuses)) (mirror made))
(clause MIR-08@e1fb2769b191 mirrored (mirror-volume handed))
(clause MIR-02@c38376db04f9 (and staged asks) (mirrors one))
(clause MIR-02@c38376db04f9 (and staged (not asks)) (mirror none) (mirrors none))
(clause MIR-03@9d4ff4cc9fdc reuses (mirror reused) (emptied yes))
(clause MIR-10@b897ee863151 (and staged empty-fails) (run-stops yes))
(clause MIR-04@2aeebf5a5c4f (and mirrored (not sigkill)) (removed yes))
(clause MIR-11@3f1ec557e469 (and staged orphan) (orphans removed))
(clause MIR-05@3f444bd9acc7 (or (and staged empty-fails) remove-fails orphan-fails) (sudo-hint said))
(not-modelled MIR-06@0742f48eae21 "where mirrors are (no setting): a standalone fact, no outcome of the model")
