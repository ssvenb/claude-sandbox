; The part of the model `polling` of before step 6.1 that is `drivers/web`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Workspace mirror"
  "REQUIREMENTS.md: Plugins › The plugin interface")

(declare-datatype Ev ((e-run) (e-catalog) (e-call) (e-request) (e-compose) (e-schedule)
                      (e-change) (e-gone) (e-start) (e-page) (e-provided)))
(declare-const ev Ev)
(define-fun in-page () Bool (= ev e-page))
; --- the situation: the rest of the polling service, and a page command --------------------------------

(declare-const has-mirror Bool)    ; the run has a mirror on this machine
(declare-const declared Bool)      ; the plugin declared the page command asked for
(declare-const arg-ok Bool)        ; an argument given where its argv ends in {arg}, none where it does not
(declare-const page-long Bool)     ; the command runs longer than 20 s
(declare-const prints-json Bool)   ; it starts and prints JSON
(assert (=> (not in-page) (not (or has-mirror declared arg-ok page-long prints-json))))
(define-fun page-runs () Bool (and in-page has-mirror declared arg-ok))
(assert (=> (not page-runs) (not (or page-long prints-json))))
; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

; Page commands.
(outcome page-cmd (runs none) in-page)
(outcome page-answer (json none) in-page)
; --- Workspace mirror -------------------------------------------------------------------------------------

(clause MIR-07@acc72b58a698 page-runs (page-cmd runs))
(clause MIR-07@acc72b58a698 (and page-runs (not page-long) prints-json) (page-answer json))
(clause MIR-09@8b413f28c621 (and in-page (not has-mirror)) (page-cmd none) (page-answer none))
(clause MIR-12@fe5b787d4d66 (and page-runs (or page-long (not prints-json))) (page-answer none))
(clause MIR-13@9f098ee6303c (and in-page (or (not declared) (not arg-ok))) (page-cmd none) (page-answer none))
; --- Plugins › The plugin interface ----------------------------------------------------------------------

(not-modelled PLG-32@217a8f383406 "who runs the declarations (the sandbox service, the polling service): a standalone fact; page commands are MIR-07's")
