; The chat bridge's model (SPEC-35): one turn of the claude agent in a web chat that has ended, the retry
; the chat bridge sets for it, and what the user does while that retry is pending, as clauses "condition
; over situation variables → outcome values". FORMAL_MODEL.md says how it is read.
;
; A situation is why the turn ended (done, the API failed after Claude Code's own retries, a usage limit
; of the user's plan, or another early end such as the user's stop), the reset time Claude Code reports
; for a usage limit, and, where a retry is pending, what the user does then (nothing yet, a prompt, a stop).

(sections
  "REQUIREMENTS.md: Agents › claude › Chat bridge")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Cause ((c-done) (c-api) (c-limit) (c-other)))
(declare-const cause Cause)
(declare-datatype Reset ((r-none) (r-past) (r-future)))   ; none reported, one not in the future, one in it
(declare-const reset Reset)
(declare-datatype Action ((u-none) (u-prompt) (u-stop)))  ; what the user does while the retry is pending
(declare-const action Action)

(define-fun api () Bool (= cause c-api))
(define-fun limit () Bool (= cause c-limit))
(define-fun retries () Bool (or api limit))   ; a retry is set (AGT-67, AGT-68, AGT-69)
(define-fun pending () Bool (and retries (= action u-none)))

(assert (=> (not limit) (= reset r-none)))     ; a reset time comes with a usage limit alone
(assert (=> (not retries) (= action u-none)))  ; no retry, nothing pending to act on

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome retry (after-2-min reset-plus-1-min after-30-min) retries)   ; when the agent is prompted to carry on
(outcome warning (reason-and-time) false)                             ; what the chat shows of it
(outcome after-action (cancelled) false)                              ; the retry, once the user acts
(outcome status (working idle) (and retries (or pending (= action u-stop)))) ; the session's reported status

; --- REQUIREMENTS.md: Agents › claude › Chat bridge ------------------------------------------------------

(clause AGT-67@2bd449bcca31 api (retry after-2-min))
(clause AGT-68@5a308bf252b4 (and limit (= reset r-future)) (retry reset-plus-1-min))
(clause AGT-69@511c46b0db1d (and limit (not (= reset r-future))) (retry after-30-min))
(clause AGT-70@6b2a93bf3f18 retries (warning reason-and-time))
(clause AGT-71@6e265e31514d (and retries (not (= action u-none))) (after-action cancelled))
(clause AGT-72@760b35d0fba5 pending (status working))
(clause AGT-73@5f54b11a0af2 (and retries (= action u-stop)) (status idle))
