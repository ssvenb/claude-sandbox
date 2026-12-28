; The agent settings' model (SPEC-29): which agent and profile one run of the sandbox runs, where the
; agent's credentials come from, its CLI version, model and reasoning effort, and whose
; uid the agent's user takes, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one start of the sandbox's run, whichever driver started it: new or resumed (and
; what a resumed run kept), the project group's agent and `agentProfile`, the run's profile's `auth`,
; `agentVersion` and `env`, whether somebody is signed in to the agent on the dashboard, whether a plugin provides the
; agent's credentials, the role's `model` and `effort` for the group, what was picked in the run's
; composer, and who runs it. "Refuse the run" is the outcome `run refused`; which refusal comes first
; is no matter here, and no requirement of these sections says the run goes on, so `run` need not be
; decided.

(sections
  "agents/claude/spec/REQUIREMENTS.md: Settings › Sandbox and agent settings"
  "agents/copilot/spec/REQUIREMENTS.md: Settings › Sandbox and agent settings"
  "src/interfaces/agent/spec/REQUIREMENTS.md: Settings › Sandbox and agent settings"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Settings › Sandbox and agent settings"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Settings › Agent profiles"
  "agents/claude/spec/REQUIREMENTS.md: Settings › Model and reasoning effort"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Settings › Model and reasoning effort"
  "src/orchestration/spec/REQUIREMENTS.md: Settings › Mounts and ownership"
  "agents/claude/spec/SECURITY.md: Settings › Sandbox and agent settings"
  "agents/copilot/spec/SECURITY.md: Settings › Sandbox and agent settings")

; --- the situation ---------------------------------------------------------------------------------------

; The agents shipped, and a name that is none of them.
(declare-datatype Agent ((ag-both) (ag-none) (ag-model) (unshipped)))   ; an agent that takes a model and an effort, neither, a model alone, none that is shipped
(declare-const group-agent Agent)    ; the group's `agent` (by default the one the core's kernel.json names)
(declare-const kept-agent Agent)     ; the agent a resumed run kept

(declare-const resumed Bool)
; A resumed run kept its agent, its profile, its model and its effort: one started before runs kept
; them kept no branch either, and SET-81 refuses to resume it (the configuration's model).
(define-fun keeps () Bool resumed)                                  ; SET-54's runs
(define-fun fresh () Bool (not resumed))                            ; "a run that is not resumed"

; The run's agent: the one it kept, else the group's.
(define-fun agent () Agent (ite keeps kept-agent group-agent))
(define-fun login-agent () Bool (or (= agent ag-both) (= agent ag-none)))   ; has a sign-in, and a login once somebody signed in

; A profile: unset (none named, or none kept), one the agent has, or one it does not have (any more).
(declare-datatype Named ((p-unset) (p-found) (p-missing)))
(declare-const group-profile Named)  ; the group's `agentProfile`, against its agent's profiles
(declare-const kept-profile Named)   ; the profile a resumed run kept, against its agent's profiles now
(define-fun picks-group () Bool fresh)                 ; takes the group's agent and profile
(define-fun has-profile () Bool (ite keeps (= kept-profile p-found) (= group-profile p-found)))

; The run's profile's settings (none without a profile).
(declare-const auth Bool)            ; it sets `auth`
(declare-const version Bool)         ; it sets `agentVersion`
(declare-datatype Env ((e-none) (e-valid) (e-invalid)))   ; its `env`; e-invalid: a name SET-56 refuses
(declare-const env Env)
(declare-const unknown-key Bool)     ; it holds a key SET-66 refuses
(declare-const legacy-key Bool)      ; it still holds `model` or `effort` (SET-62)
(assert (=> (not has-profile) (and (not auth) (not version) (= env e-none) (not unknown-key) (not legacy-key))))
(assert (=> (not (= agent ag-both)) (= env e-none)))   ; another agent's profile with `env`: an unknown key
(declare-const bad-name Bool)        ; a profile of this machine's is misnamed, or a name repeats in an agent's

(declare-const signed-in Bool)       ; the agent service keeps a login of the run's agent (AGS-08)
(declare-const plugin-creds Bool)    ; a plugin of the run provides the agent's credentials
(declare-const registry Bool)        ; the npm registry names a latest release within 10 seconds

; The role's `model` and `effort` for the group, now: unset, valid, or one SET-61/SET-71 refuses.
(declare-datatype Setting ((s-unset) (s-valid) (s-invalid)))
(declare-const role-model Setting)
(declare-const role-effort Setting)
(declare-const ss-effort Bool)       ; `start_session` names a reasoning effort for the run (ORC-84)
(assert (=> ss-effort fresh))
(declare-const picked-model Bool)    ; a model was picked in the run's composer
(declare-const picked-effort Bool)   ; an effort was picked in the run's composer
(assert (=> fresh (and (not picked-model) (not picked-effort))))
(declare-const chat Bool)            ; the run is resumed behind its chat bridge
(declare-const offered Bool)         ; its agent still offers the model the run last ran with
(assert (=> (not (and resumed chat)) offered))

(declare-const root Bool)            ; root (uid 0) runs the sandbox's run

(define-fun role-or-default () Bool (not (= role-model s-unset)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome run (refused) false)
(outcome agent-of (group kept) true)                        ; whose choice the run's agent is
(outcome profile (named defaults started none) true)        ; the run's profile; none: refused
(outcome credentials (token login plugin refused) login-agent)
(outcome version (pinned latest image) true)
(outcome env-vars (profile refused) (and (= agent ag-both) (not (= env e-none))))
(outcome model (role opus-5-5 picked started) (= agent ag-both))
(outcome effort (session role medium picked started) (= agent ag-both))
(outcome legacy (ignored) false)
(outcome node-uid (host-user image) true)

; --- Sandbox and agent settings --------------------------------------------------------------------------

(clause SET-02@a1f4cec186cc version (version pinned))
(clause SET-02@a1f4cec186cc (and (not version) registry) (version latest))
(clause SET-72@ae7040dba59a (and (not version) (not registry)) (version image))
(clause SET-03@ea6456f33122 (and (= agent ag-both) auth) (credentials token))
(clause SET-04@77df9a7b342d (and (= agent ag-both) (not auth) (not signed-in) (not plugin-creds))
  (credentials refused) (run refused))
(clause SET-55@7a3388097bb1 (and (= agent ag-both) (= env e-valid)) (env-vars profile))
(clause SET-56@1b8cfed1ddba (and (= agent ag-both) (= env e-invalid)) (env-vars refused) (run refused))
(clause SET-09@7a00cc819d8c (and (= agent ag-none) auth) (credentials token))
(clause SET-10@57309e36462d (and (= agent ag-none) (not auth) (not signed-in) (not plugin-creds))
  (credentials refused) (run refused))
(clause SET-70@8948ce83a710 (and login-agent (not auth) (not signed-in) plugin-creds) (credentials plugin))

; SECURITY.md
(clause SET-43@63dcd053b7d4 (and (= agent ag-both) signed-in (not auth)) (credentials login))
(not-modelled SEC-144@1b3950b81bb4 "where the models are asked for: a standalone fact, no outcome of a run's settings")
(clause SET-44@283a2ea3b118 (and (= agent ag-none) signed-in (not auth)) (credentials login))

; --- Agent profiles --------------------------------------------------------------------------------------

(not-modelled SET-45@ad1f486e64e9 "a standalone fact: where the profiles are read from")
(not-modelled SET-46@978b6ba89d7b "a standalone fact: what a profile holds; SET-66 refuses anything else")
(clause SET-47@8648e2e0cd31 bad-name (run refused))
(clause SET-66@3a3dec08aab2 unknown-key (run refused))
(clause SET-48@5aef0d5ac861 fresh (agent-of group))
(clause SET-69@ba0c1b0796df (= agent unshipped) (run refused))
(clause SET-49@56a5dab15ca5 (and fresh (= group-profile p-found)) (profile named))
(clause SET-50@13311fd7298a (and fresh (= group-profile p-unset)) (profile defaults))
(clause SET-51@c19cb3398439 (and fresh (= group-profile p-missing)) (profile none) (run refused))
(not-modelled SET-52@3499745a94ed "a standalone fact: the login is the agent's, not a profile's (the situation's signed-in)")
(clause SET-54@777121b74be2 keeps (agent-of kept))
(clause SET-54@777121b74be2 (and keeps (not (= kept-profile p-missing))) (profile started))
(clause SET-67@51dfa4a4f63c (and keeps (= kept-profile p-missing)) (profile none) (run refused))
(clause SET-75@0d673b6d54e8 (and resumed picked-model offered) (model picked))
(clause SET-75@0d673b6d54e8 (and resumed (not picked-model) offered) (model started))
(clause SET-75@0d673b6d54e8 (and resumed picked-effort) (effort picked))
(clause SET-75@0d673b6d54e8 (and resumed (not picked-effort)) (effort started))
; Outside the modelled sections, given a clause for SET-75's exception (Web UI › Session chat).
(clause WEB-219@5e22b596c9b8 (and resumed chat (not offered) role-or-default) (model role))
(clause WEB-219@5e22b596c9b8 (and resumed chat (not offered) (not role-or-default) (= agent ag-both)) (model opus-5-5))

; --- Model and reasoning effort --------------------------------------------------------------------------

(not-modelled SET-57@125c03df90f5 "a standalone fact: where a run's reasoning effort is read from; SET-59 and SET-75 decide the run's")
(not-modelled SET-77@ac8f2fdea1d7 "a standalone fact: where a run's model is read from and what it holds, taken as written (no alias check at the run: WEB-281 refuses one on saving); SET-60 and SET-75 decide the run's")
(clause SET-59@382124c74f75 (and (= agent ag-both) fresh (not ss-effort) (not (= role-effort s-unset))) (effort role))
(clause SET-59@382124c74f75 (and (= agent ag-both) fresh (not ss-effort) (= role-effort s-unset)) (effort medium))
; Outside the modelled sections, given a clause for SET-59's exception (Plugins › orchestrator).
(clause ORC-84@028d9289d57e ss-effort (effort session))
(clause SET-60@003c25329835 (and (= agent ag-both) fresh role-or-default) (model role))
(clause SET-60@003c25329835 (and (= agent ag-both) fresh (not role-or-default)) (model opus-5-5))
(clause SET-61@c0b9ebc675b2 (= role-effort s-invalid) (run refused))
(clause SET-71@9e1d877e3d00 (= role-model s-invalid) (run refused))
(clause SET-62@41cb452a667f legacy-key (legacy ignored))
(clause SET-64@6bcfc6d4556f (and (not (= role-effort s-unset)) (or (= group-agent ag-none) (= group-agent ag-model)))
  (run refused))
(clause SET-64@6bcfc6d4556f (and (not (= role-model s-unset)) (= group-agent ag-none)) (run refused))

; --- Mounts and ownership --------------------------------------------------------------------------------

(clause SET-36@bbe6ded78113 (not root) (node-uid host-user))
(clause SET-74@3bacf0a16333 root (node-uid image))
