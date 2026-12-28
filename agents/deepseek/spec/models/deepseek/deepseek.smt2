; The part of the model `agents` of before step 6.1 that is `agents/deepseek`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Agents › deepseek"
  "SECURITY.md: Agents › deepseek")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((ev-start) (ev-sign-in) (ev-forget)))   ; a run's start, or a hook outside a run
(declare-const event Event)
(declare-datatype Agent ((a-deepseek)))
(declare-const agent Agent)

; The agent interface.
(declare-const reg-bad Bool)      ; agent.py has no register(api), or it or a home or host hook raises or dies
(declare-const has-bash Bool)     ; the agent has a home.sh, host.sh, after-sign-in.sh or forget-run.sh

; Its credentials.
(declare-const auth-set Bool)     ; the run's profile's `auth` names a token of the agent's type
(declare-const signed-in Bool)   ; the agent service keeps a login of the agent, from a sign-in on the dashboard (with a sign-in alone)
(declare-const plugin-auth Bool)  ; a plugin supplies the agent's credentials (agent_auth_provide)
(declare-const other-stop Bool)   ; a stop of another model's (the agent settings', a plugin's)

; The deepseek agent.
(declare-const url-bad Bool)      ; the profile's `apiUrl` is not an http or https URL
(declare-const offered Bool)      ; DeepSeek Harness offers a model of the name AGT-56 gives

; How the run is started.
(declare-const chat Bool)         ; run.sh --chat (a web chat); else in a terminal
(declare-const resumed Bool)
(declare-const kept Bool)         ; the agent still has the run's conversation (transcript, session)
(define-fun deepseek () Bool (= agent a-deepseek))
(define-fun start () Bool (= event ev-start))
(define-fun loaded () Bool (and start (not reg-bad) (not has-bash)))   ; the agent's hooks run

; Which credential the agent runs with.
(define-fun by-token () Bool auth-set)
(define-fun by-login () Bool (and (not auth-set) signed-in))
(define-fun own-cred () Bool (or by-token by-login))
(define-fun deepseek-stops () Bool (and deepseek (or url-bad (and (not auth-set) (not plugin-auth)))))
(define-fun own-stops () Bool deepseek-stops)   ; for a reason of the agent's own
(define-fun stops () Bool (or reg-bad has-bash own-stops other-stop))
(define-fun up () Bool (and start (not stops)))   ; the run went on: the agent's CLI is launched
(define-fun terminal () Bool (not chat))
(define-fun new-conversation () Bool (or (not resumed) (not kept)))
(define-fun has-login () Bool false)   ; the agent has a sign-in
(define-fun chat-alone () Bool true)              ; it runs in a chat alone
(assert (=> (not has-login) (not signed-in)))   ; no sign-in, so no login
; An agent with a sign-in and no credential at all is refused by the agent settings' model.
(assert (=> (and has-login (not auth-set) (not signed-in) (not plugin-auth)) other-stop))
(assert (=> (not deepseek) (and (not url-bad) offered)))
(assert (=> (not resumed) (not kept)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome startup (stops) false)                          ; the start stops with an error message

(outcome credential (token login plugin) up)             ; what the agent's CLI runs with
(outcome api-route (declared none) up)                   ; the agent's route to its API
(outcome route-allows (listed-only) false)               ; the route's paths and methods
(outcome route-credential (token login key) (and up own-cred)) ; what the route adds
(outcome container-env (proxied none) up)                ; the agent's base URLs and placeholder token
(outcome credential-in-container (none) false)           ; what of the agent's credential enters it

(outcome ui (terminal-cli bridge refused) (and up (or terminal chat-alone)))
(outcome exit (status-1) false)
(outcome conversation (carried new) (and up resumed (not (and chat-alone terminal)))) ; one that runs in a chat alone ends at once in a terminal
(outcome history (not-replayed) false)
(outcome model (named dsh-default) (and up deepseek chat new-conversation))
(outcome model-warning (shown) false)
(outcome harness-config (approve-all-no-telemetry) false)
(outcome briefing-as (user-global-instructions) false)

(outcome kept-until-deleted (yes) false)                 ; the run's sessions or dsh home, on the host

; --- REQUIREMENTS.md: Agents › deepseek ------------------------------------------------------------------

(clause AGT-52@50ec3fbc30e9 (and up deepseek auth-set) (credential token))
(clause AGT-52@50ec3fbc30e9 (and up deepseek (not auth-set) plugin-auth) (credential plugin))
(not-modelled AGT-99@56f0b5fbacac "the authentication types that are declared: a standalone fact of the manifest, no outcome of a run")
(not-modelled AGT-102@64cc28f53252 "which CLI the agent is: a standalone fact, cannot conflict")
(clause AGT-53@d31330e0fdcb (and loaded deepseek (not auth-set) (not plugin-auth)) (startup stops))
(clause AGT-54@564b92207cea (and up deepseek chat) (ui bridge))
(clause AGT-55@bd6e39e76cab (and up deepseek terminal) (ui refused) (exit status-1))
(clause AGT-56@40dff375112f (and up deepseek chat new-conversation offered) (model named))
(clause AGT-57@af1a87ca9175 (and up deepseek chat new-conversation (not offered)) (model dsh-default) (model-warning shown))
(clause AGT-58@319d7838546d (and up deepseek) (harness-config approve-all-no-telemetry))
(clause AGT-59@f6dd5d72c844 (and up deepseek chat) (briefing-as user-global-instructions))
(clause AGT-60@c2340fede629 (and up deepseek auth-set) (api-route declared) (route-allows listed-only) (route-credential key))
(clause AGT-66@d372478c4a1d (and loaded deepseek url-bad) (startup stops))
(clause AGT-61@74d34db4a9c1 (and up deepseek auth-set) (container-env proxied))
(clause AGT-88@f87815dbd135 (and up deepseek (not auth-set) plugin-auth) (api-route none) (container-env none))
(clause AGT-62@e76233d54eb1 (and up deepseek) (kept-until-deleted yes))
(clause AGT-63@d59db305759b (and up deepseek chat resumed kept) (conversation carried))
(clause AGT-63@d59db305759b (and up deepseek chat resumed (not kept)) (conversation new))
(clause AGT-64@0336072d78e9 (and up deepseek chat resumed) (history not-replayed))

; --- SECURITY.md: Agents › deepseek ----------------------------------------------------------------------

(clause AGT-65@f6bffe73b5c0 (and up deepseek auth-set) (credential-in-container none))
(not-modelled SEC-145@7370a61a0b94 "where the models are asked for: a standalone fact, no outcome of a start")
