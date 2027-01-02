; A session: its start, step by step, and its end. FORMAL_MODEL.md says how this is read.
; A situation is one start or resume that a driver asks for.

(sections
  "REQUIREMENTS.md: Sessions"
  "REQUIREMENTS.md: The agent's container › Image"
  "REQUIREMENTS.md: The agent's container › Start")

; --- the situation ---------------------------------------------------------------------------------------

(declare-const running Bool)       ; a session of the run runs already
(declare-const plan-ok Bool)
(declare-const variables-clash Bool) ; two declare one variable with different values: a plan that is refused
(declare-const tokens-ok Bool)
(declare-const image-there Bool)   ; an image built from the same inputs
(declare-const installs Bool)      ; the packages can be installed and the build commands succeed
(declare-const sidecars-ok Bool)
(declare-datatype Command ((none) (fails) (fails-warn-only) (background-ends)))
(declare-const command Command)    ; what goes wrong with a start command
(declare-const driver-gone Bool)   ; the driver that shows the session goes away
(declare-const agent-ends Bool)

(assert (=> variables-clash (not plan-ok)))
(assert (=> image-there installs))
(define-fun to-image () Bool (and (not running) plan-ok tokens-ok))
(define-fun to-container () Bool (and to-image installs sidecars-ok))
(define-fun agent-runs () Bool (and to-container (not (= command fails))))
(assert (=> (or driver-gone agent-ends) agent-runs))

; --- outcomes --------------------------------------------------------------------------------------------

(outcome asked (taken conflict) true)
(outcome image (built reused) to-image)
(outcome container (started not-started) (not running))
(outcome agent (starts never) (not running))
(outcome session (goes-on ends) (not running))
(outcome shown (build-lines command-lines why) false)
(outcome told (yes no) false)
(outcome again (yes no) (= command background-ends))

; --- clauses ---------------------------------------------------------------------------------------------

(clause SBX-69@3c7c2383d4c5 running (asked conflict))
(clause SBX-67@8a4c42cc6053 (not running) (asked taken))
(clause SBX-67@8a4c42cc6053 to-container (container started))
(clause SBX-68@bc1f408a4258 (and (not running) (not to-container)) (container not-started) (agent never) (session ends))
(not-modelled SBX-89@ece4e5b89ad5 "who does a step, not what comes of it")
(clause INST-02@bd76bdb66da4 (and driver-gone (not agent-ends)) (session goes-on))
(clause INST-05@b98c10f534e9 agent-ends (session ends))
(not-modelled SBX-70@72fc84526607 "how a session is stopped")
(not-modelled SBX-71@77f96bb0dfd7 "what is tidied up after the end")
(not-modelled SBX-10@fa42c3e42ad2 "the service's own restart")
(not-modelled SBX-60@608ba8f2ef0c "what is kept of a log")

(not-modelled SBX-73@1bfccc3cb32f "the order within the build")
(clause INST-31@07795dac8034 (and to-image (not image-there)) (image built))
(clause INST-31@07795dac8034 (and to-image image-there) (image reused))
(clause SBX-74@6d993dbc015b (and to-image (not installs)) (session ends) (shown build-lines))
(not-modelled INST-32@87b79e7214d5 "when a build's turn comes")
(not-modelled INST-136@1ef4ef529167 "which images are removed")
(not-modelled PS-09@c509ea46ff06 "what the base image holds")

(clause SBX-75@1d181ac35f51 agent-runs (agent starts))
(clause SBX-76@29e1e66cd89a (and to-container (= command fails)) (agent never) (session ends) (shown command-lines))
(clause SBX-76@29e1e66cd89a (and to-container (= command fails-warn-only)) (agent starts) (told yes))
(clause SBX-77@d42c0b424003 (= command background-ends) (again yes))
(clause SBX-78@70dec48307b3 (and (not running) variables-clash) (session ends) (shown why))
(not-modelled SBX-79@9b73c80bb56b "what the briefing holds")
(not-modelled SET-36@85acf77ff04f "whose uid the agent has")
(waive gap session (and agent-runs (not driver-gone) (not agent-ends)) "nothing happens, and nothing has to be said")
(waive gap again (not to-container) "no start command ran")
