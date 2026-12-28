; The part of the model `small-plugins` of before step 6.1 that is `plugins/data-mounts`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Plugins › data-mounts")

; --- the situation: what a plugin is switched on for ------------------------------------------------------------

(declare-const dm Bool)              ; the run's configuration switches data-mounts on
(declare-const read-only Bool)       ; its `readOnly` is true
(declare-const other-stop Bool)
(define-fun stops () Bool other-stop)
(define-fun up () Bool (not stops))   ; the run's container starts
; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------------

(outcome data (mounted) false)                           ; the project's data directory at /data
(outcome data-mode (read-only read-write-as-user) (and dm up)) ; what the agent may do to /data

; --- REQUIREMENTS.md: Plugins › data-mounts ---------------------------------------------------------------------

(clause DM-01@ed955fea3243 (and dm up) (data mounted))
(clause DM-02@98e0423613ff (and dm up read-only) (data-mode read-only))
(clause DM-03@089ea3f68e52 (and dm up (not read-only)) (data-mode read-write-as-user))
(not-modelled DM-05@636639852281 "what the documentation says of where a project's data lies: a standalone fact, cannot conflict")
