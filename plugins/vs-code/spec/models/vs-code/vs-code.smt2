; The part of the model `workspace` of before step 6.1 that is `plugins/vs-code`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Plugins › vs-code")

; --- the situation: what a plugin is switched on for ------------------------------------------------------------

(declare-const vsc Bool)               ; the run's configuration switches vs-code on
; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) ----------------------------------------------------------

(outcome mirror (on-host) false)                        ; the run's /workspace mirrored on this machine

; --- REQUIREMENTS.md: Plugins › vs-code ------------------------------------------------------------------

(not-modelled VSC-01@aa607115bc5b "availability for every agent: no requiredAgent, PLG-08 in the configuration's model")
(clause VSC-02@39a251df951c vsc (mirror on-host))
