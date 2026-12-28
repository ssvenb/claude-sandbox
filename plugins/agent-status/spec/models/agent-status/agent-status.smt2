; The part of the model `small-plugins` of before step 6.1 that is `plugins/agent-status`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Plugins › agent-status")

; --- the situation: agent-status -----------------------------------------------------------------------------

(declare-const ast Bool)             ; the run's configuration switches agent-status on
(declare-const featured Bool)          ; the run's agent has the feature that agent-status needs
(declare-datatype Hook ((h-none) (h-prompt) (h-tool) (h-question) (h-permission) (h-stop)))   ; the agent's last hook event
(declare-const hook Hook)
(declare-const terminal-ok Bool)     ; the agent's terminal can be written to
(declare-const webhook Bool)         ; `webhook` is set
(declare-datatype Change ((sc-none) (sc-idle) (sc-startup-idle) (sc-question) (sc-working)))   ; a change of the session's status
(declare-const change Change)
(declare-const google Bool)          ; `webhookType` is google-chat (else generic, the default)

(define-fun ast-on () Bool (and ast featured))
(assert (=> (not ast-on) (= hook h-none)))
; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------------

(outcome ast-runs (no) false)                            ; agent-status for an agent without the feature
(outcome terminal-var (working question idle) (and ast-on terminal-ok (not (= hook h-none)))) ; agent_status
(outcome hook-failure (silent) false)                    ; the hook where the terminal cannot be told
(outcome post (sent none) false)                         ; the webhook's POST on a change of status
(outcome body (generic google-chat) false)               ; the POST's body

; --- REQUIREMENTS.md: Plugins › agent-status --------------------------------------------------------------------

(clause AST-01@14bb22040f43 (and ast (not featured)) (ast-runs no))
(clause AST-02@3394c02ecb73 (and ast-on terminal-ok (or (= hook h-prompt) (= hook h-tool))) (terminal-var working))
(clause AST-02@3394c02ecb73 (and ast-on terminal-ok (or (= hook h-question) (= hook h-permission))) (terminal-var question))
(clause AST-02@3394c02ecb73 (and ast-on terminal-ok (= hook h-stop)) (terminal-var idle))
(clause AST-06@0eeca3388068 (and ast-on (not terminal-ok) (not (= hook h-none))) (hook-failure silent))
(clause AST-03@66299c6ae4d4 (and ast-on webhook (or (= change sc-idle) (= change sc-question))) (post sent))
(clause AST-03@66299c6ae4d4 (and ast-on webhook (= change sc-startup-idle)) (post none))
(clause AST-04@4d26ed78e56e (and ast-on webhook (or (= change sc-idle) (= change sc-question)) (not google)) (body generic))
(clause AST-05@02de3ff8de43 (and ast-on webhook (or (= change sc-idle) (= change sc-question)) google) (body google-chat))
