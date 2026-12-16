; The agent settings' model (SPEC-29): which agent and profile one run of the sandbox runs, where the
; agent's credentials come from, its home mount, its CLI version, model and reasoning effort, and whose
; uid the agent's user takes, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one start of the sandbox's run, whichever driver started it: new or resumed (and
; what a resumed run kept), the project group's agent and `agentProfile`, the run's profile's `auth`,
; `agentVersion` and `env`, the agent's `homeMount` and `homeDir`, whether a plugin provides the
; agent's credentials, the role's `model` and `effort` for the group, what was picked in the run's
; composer, and who runs it. "Refuse the run" is the outcome `run refused`; which refusal comes first
; is no matter here, and no requirement of these sections says the run goes on, so `run` need not be
; decided.

(sections
  "REQUIREMENTS.md: Settings › Sandbox and agent settings"
  "REQUIREMENTS.md: Settings › Agent profiles"
  "REQUIREMENTS.md: Settings › Model and reasoning effort"
  "REQUIREMENTS.md: Settings › Mounts and ownership"
  "SECURITY.md: Settings › Sandbox and agent settings")

; --- the situation ---------------------------------------------------------------------------------------

; The agents shipped, and a name that is none of them.
(declare-datatype Agent ((claude) (copilot) (deepseek) (unshipped)))
(declare-const group-agent Agent)    ; the group's `agent` (default claude)
(declare-const kept-agent Agent)     ; the agent a resumed run kept

(declare-const resumed Bool)
(declare-const orc-effort Bool)     ; the orchestrator's start_session started it with an `effort` (ORC-86)
; What a resumed run kept: nothing (started before runs kept anything), its agent and profile alone
; (started before runs kept their model and effort), or those and its model and effort.
(declare-datatype Kept ((k-nothing) (k-agent-profile) (k-all)))
(declare-const kept Kept)
(assert (=> (not resumed) (= kept k-nothing)))
(define-fun keeps () Bool (and resumed (not (= kept k-nothing))))   ; SET-54's runs
(define-fun old-run () Bool (and resumed (= kept k-nothing)))       ; SET-73's runs
(define-fun fresh () Bool (not resumed))                            ; "a run that is not resumed"

; The run's agent: the one it kept, else the group's.
(define-fun agent () Agent (ite keeps kept-agent group-agent))
(define-fun login-agent () Bool (or (= agent claude) (= agent copilot)))   ; has homeMount and a login

; A profile: unset (none named, or none kept), one the agent has, or one it does not have (any more).
(declare-datatype Named ((p-unset) (p-found) (p-missing)))
(declare-const group-profile Named)  ; the group's `agentProfile`, against its agent's profiles
(declare-const kept-profile Named)   ; the profile a resumed run kept, against its agent's profiles now
(define-fun picks-group () Bool (or fresh old-run))                 ; takes the group's agent and profile
(define-fun has-profile () Bool (ite keeps (= kept-profile p-found) (= group-profile p-found)))

; The run's profile's settings (none without a profile).
(declare-const auth Bool)            ; it sets `auth`
(declare-const version Bool)         ; it sets `agentVersion`
(declare-datatype Env ((e-none) (e-valid) (e-invalid)))   ; its `env`; e-invalid: a name SET-56 refuses
(declare-const env Env)
(declare-const unknown-key Bool)     ; it holds a key SET-66 refuses
(declare-const legacy-key Bool)      ; it still holds `model` or `effort` (SET-62)
(assert (=> (not has-profile) (and (not auth) (not version) (= env e-none) (not unknown-key) (not legacy-key))))
(assert (=> (not (= agent claude)) (= env e-none)))   ; another agent's profile with `env`: an unknown key
(declare-const bad-name Bool)        ; a profile of this machine's is misnamed, or a name repeats in an agent's

(declare-const home-mount Bool)      ; the run's agent's `homeMount`
(declare-const home-dir Bool)        ; its `homeDir` is a directory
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
(outcome home (mounted left-out refused) login-agent)
(outcome version (pinned latest image) true)
(outcome env-vars (profile refused) (and (= agent claude) (not (= env e-none))))
(outcome model (role opus-5-5 picked started) (= agent claude))
(outcome effort (session role medium picked started) (= agent claude))
(outcome legacy (ignored) false)
(outcome node-uid (host-user image) true)

; --- Sandbox and agent settings --------------------------------------------------------------------------

(clause SET-02@a1f4cec186cc version (version pinned))
(clause SET-02@a1f4cec186cc (and (not version) registry) (version latest))
(clause SET-72@ae7040dba59a (and (not version) (not registry)) (version image))
(clause SET-03@e5e5f9f3fa2a (and (= agent claude) auth) (credentials token))
(clause SET-04@837493a5a0c0 (and (= agent claude) (not auth) (not home-mount) (not plugin-creds))
  (credentials refused) (run refused))
(clause SET-55@76f648b8b382 (and (= agent claude) (= env e-valid)) (env-vars profile))
(clause SET-56@1b8cfed1ddba (and (= agent claude) (= env e-invalid)) (env-vars refused) (run refused))
(not-modelled SET-08@b1fb2581dc9c "which directory the copy is taken from, not whether there is one: SET-07 and SET-68 decide that")
(clause SET-09@13c61405a40d (and (= agent copilot) auth) (credentials token))
(clause SET-10@7154267dcb99 (and (= agent copilot) (not auth) (not home-mount) (not plugin-creds))
  (credentials refused) (run refused))
(not-modelled SET-12@29b986c5700e "which directory the copy is taken from, not whether there is one: SET-11 and SET-68 decide that")
(clause SET-68@aad9c7de7a6d (and login-agent home-mount (not home-dir)) (home refused) (run refused))
(clause SET-70@3c8359698084 (and login-agent (not auth) (not home-mount) plugin-creds) (credentials plugin))

; SECURITY.md
(clause SET-07@a59f1fa95e8c (and (= agent claude) home-mount home-dir) (home mounted))
(clause SET-07@a59f1fa95e8c (and (= agent claude) (not home-mount)) (home left-out))
(clause SET-43@291e26c70414 (and (= agent claude) home-mount (not auth)) (credentials login))
(clause SET-11@402652e29ecc (and (= agent copilot) home-mount home-dir) (home mounted))
(clause SET-11@402652e29ecc (and (= agent copilot) (not home-mount)) (home left-out))
(clause SET-44@c8f270607b72 (and (= agent copilot) home-mount (not auth)) (credentials login))

; --- Agent profiles --------------------------------------------------------------------------------------

(not-modelled SET-45@ad1f486e64e9 "a standalone fact: where the profiles are read from")
(not-modelled SET-46@ddf24aa3d14e "a standalone fact: what a profile holds; SET-66 refuses anything else")
(clause SET-47@8648e2e0cd31 bad-name (run refused))
(clause SET-66@3a3dec08aab2 unknown-key (run refused))
(clause SET-48@9df1ba7a0cdd fresh (agent-of group))
(clause SET-69@ba0c1b0796df (= agent unshipped) (run refused))
(clause SET-49@56a5dab15ca5 (and fresh (= group-profile p-found)) (profile named))
(clause SET-50@13311fd7298a (and fresh (= group-profile p-unset)) (profile defaults))
(clause SET-51@c19cb3398439 (and fresh (= group-profile p-missing)) (profile none) (run refused))
(not-modelled SET-52@8601a6281adb "a standalone fact: homeMount and homeDir are the agent's, not a profile's (the situation's home-mount, home-dir)")
(clause SET-54@777121b74be2 keeps (agent-of kept))
(clause SET-54@777121b74be2 (and keeps (not (= kept-profile p-missing))) (profile started))
(clause SET-67@51dfa4a4f63c (and keeps (= kept-profile p-missing)) (profile none) (run refused))
(clause SET-73@0557aaaaaa6d old-run (agent-of group))
(clause SET-73@0557aaaaaa6d (and old-run (= group-profile p-found)) (profile named))
(clause SET-73@0557aaaaaa6d (and old-run (= group-profile p-unset)) (profile defaults))
(clause SET-73@0557aaaaaa6d (and old-run (= group-profile p-missing)) (profile none) (run refused))
(clause SET-75@9ae759ce5597 (and resumed picked-model offered) (model picked))
(clause SET-75@9ae759ce5597 (and resumed (not picked-model) (= kept k-all) offered) (model started))
(clause SET-75@9ae759ce5597 (and resumed picked-effort) (effort picked))
(clause SET-75@9ae759ce5597 (and resumed (not picked-effort) (= kept k-all)) (effort started))
(clause SET-63@c26257e93e9c (and resumed (not picked-model) (not (= kept k-all)) role-or-default) (model role))
(clause SET-63@c26257e93e9c (and resumed (not picked-model) (not (= kept k-all)) (not role-or-default) (= agent claude))
  (model opus-5-5))
(clause SET-63@c26257e93e9c (and resumed (not picked-effort) (not (= kept k-all)) orc-effort) (effort started))
(clause SET-63@c26257e93e9c (and resumed (not picked-effort) (not (= kept k-all)) (not orc-effort) (not (= role-effort s-unset)))
  (effort role))
(clause SET-63@c26257e93e9c (and resumed (not picked-effort) (not (= kept k-all)) (not orc-effort) (= role-effort s-unset) (= agent claude))
  (effort medium))
; Outside the modelled sections, given a clause for SET-75's exception (Web UI › Session chat).
(clause WEB-219@5e22b596c9b8 (and resumed chat (not offered) role-or-default) (model role))
(clause WEB-219@5e22b596c9b8 (and resumed chat (not offered) (not role-or-default) (= agent claude)) (model opus-5-5))

; --- Model and reasoning effort --------------------------------------------------------------------------

(not-modelled SET-57@7431e634ac4a "a standalone fact: where a claude run's reasoning effort is read from; SET-59, SET-63 and SET-75 decide the run's")
(not-modelled SET-77@6731f709958c "a standalone fact: where a run's model is read from and what it holds, taken as written (no alias check at the run: WEB-281 refuses one on saving); SET-60, SET-63 and SET-75 decide the run's")
(clause SET-59@b60ebb90ae2f (and (= agent claude) fresh (not ss-effort) (not (= role-effort s-unset))) (effort role))
(clause SET-59@b60ebb90ae2f (and (= agent claude) fresh (not ss-effort) (= role-effort s-unset)) (effort medium))
; Outside the modelled sections, given a clause for SET-59's exception (Plugins › orchestrator).
(clause ORC-84@028d9289d57e ss-effort (effort session))
(clause SET-60@003c25329835 (and (= agent claude) fresh role-or-default) (model role))
(clause SET-60@003c25329835 (and (= agent claude) fresh (not role-or-default)) (model opus-5-5))
(clause SET-61@c0b9ebc675b2 (= role-effort s-invalid) (run refused))
(clause SET-71@9e1d877e3d00 (= role-model s-invalid) (run refused))
(clause SET-62@41cb452a667f legacy-key (legacy ignored))
(clause SET-64@250515925a4e (and (not (= role-effort s-unset)) (or (= group-agent copilot) (= group-agent deepseek)))
  (run refused))
(clause SET-64@250515925a4e (and (not (= role-model s-unset)) (= group-agent copilot)) (run refused))

; --- Mounts and ownership --------------------------------------------------------------------------------

(not-modelled SET-35@5b9e1d4b723c "a standalone fact: who adds the container's mounts; the home mount (SET-07, SET-11) is the agent's pass_mount")
(clause SET-36@945f06d6cf71 (not root) (node-uid host-user))
(clause SET-74@3bacf0a16333 root (node-uid image))
