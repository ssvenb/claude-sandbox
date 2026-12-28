; The part of the model `agents` of before step 6.1 that is `agents/copilot`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Agents › copilot"
  "SECURITY.md: Agents › copilot")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((ev-start) (ev-sign-in) (ev-forget)))   ; a run's start, or a hook outside a run
(declare-const event Event)
(declare-datatype Agent ((a-copilot)))
(declare-const agent Agent)

; The agent interface.
(declare-const reg-bad Bool)      ; agent.py has no register(api), or it or a home or host hook raises or dies
(declare-const has-bash Bool)     ; the agent has a home.sh, host.sh, after-sign-in.sh or forget-run.sh

; Its credentials.
(declare-const auth-set Bool)     ; the run's profile's `auth` names a token of the agent's type
(declare-const signed-in Bool)   ; the agent service keeps a login of the agent, from a sign-in on the dashboard (with a sign-in alone)
(declare-const plugin-auth Bool)  ; a plugin supplies the agent's credentials (agent_auth_provide)
(declare-const login-ok Bool)     ; that login is complete: it has what the agent's requirements name
(declare-const other-stop Bool)   ; a stop of another model's (the agent settings', a plugin's)

; The copilot agent's home and Copilot API.
(declare-datatype Capi ((capi-named) (capi-foreign) (capi-unknown)))  ; what GitHub names as the Copilot API:
(declare-const capi Capi)         ; an https host under githubcopilot.com, another, or nothing the host could ask

; How the run is started.
(declare-const chat Bool)         ; run.sh --chat (a web chat); else in a terminal
(declare-const resumed Bool)
(declare-const kept Bool)         ; the agent still has the run's conversation (transcript, session)
(declare-const briefing Bool)     ; the run has a briefing
(declare-const task Bool)         ; run.sh --task gave a task
(define-fun copilot () Bool (= agent a-copilot))
(define-fun start () Bool (= event ev-start))
(define-fun loaded () Bool (and start (not reg-bad) (not has-bash)))   ; the agent's hooks run

; Which credential the agent runs with.
(define-fun by-token () Bool auth-set)
(define-fun by-login () Bool (and (not auth-set) signed-in))
(define-fun by-plugin () Bool (and (not auth-set) (not signed-in) plugin-auth))
(define-fun own-cred () Bool (or by-token by-login))
(define-fun copilot-stops () Bool (and copilot by-login (not login-ok)))
(define-fun own-stops () Bool copilot-stops)   ; for a reason of the agent's own
(define-fun stops () Bool (or reg-bad has-bash own-stops other-stop))
(define-fun up () Bool (and start (not stops)))   ; the run went on: the agent's CLI is launched
(define-fun terminal () Bool (not chat))
(define-fun has-login () Bool true)   ; the agent has a sign-in
(define-fun chat-alone () Bool false)              ; it runs in a chat alone
(assert (=> (not has-login) (not signed-in)))   ; no sign-in, so no login
(assert (=> (not has-login) (not login-ok)))
; An agent with a sign-in and no credential at all is refused by the agent settings' model.
(assert (=> (and has-login (not auth-set) (not signed-in) (not plugin-auth)) other-stop))
(assert (=> (not copilot) (= capi capi-unknown)))
(assert (=> (not resumed) (not kept)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome startup (stops) false)                          ; the start stops with an error message

(outcome credential (token login plugin) up)             ; what the agent's CLI runs with
(outcome api-route (declared none) up)                   ; the agent's route to its API
(outcome github-route (declared none) (and up copilot))  ; the copilot agent's github route
(outcome route-allows (listed-only) false)               ; the route's paths and methods
(outcome route-credential (token login key) (and up own-cred)) ; what the route adds
(outcome container-env (proxied none) up)                ; the agent's base URLs and placeholder token
(outcome credential-in-container (none) false)           ; what of the agent's credential enters it
(outcome github-token-to (copilot-only) false)           ; where the user's GitHub token is sent
(outcome capi-upstream (named default) (and up copilot own-cred)) ; the copilot-api route's upstream
(outcome login-read (within-2-s) false)                  ; from when a changed login goes with a route's requests

(outcome ui (terminal-cli bridge refused) (and up (or terminal chat-alone)))
(outcome first-message (briefing-task briefing-wait task none) (and up has-login terminal))
(outcome conversation (carried new) (and up resumed (not (and chat-alone terminal)))) ; one that runs in a chat alone ends at once in a terminal
(outcome copilot-home (mounted) false)                   ; the run's home copy, at ~/.copilot
(outcome home-from (sandbox-alone) (and up has-login (not resumed))) ; what a new run's home holds: nothing of the user's own

(outcome kept-until-deleted (yes) false)                 ; the run's sessions or dsh home, on the host

; --- REQUIREMENTS.md: Agents › copilot -------------------------------------------------------------------

(clause AGT-33@7f39d0a6084d (and up copilot by-token) (credential token))
(clause AGT-33@7f39d0a6084d (and up copilot by-login) (credential login))
(clause AGT-33@7f39d0a6084d (and up copilot by-plugin) (credential plugin))
(not-modelled AGT-98@96d6de4415fe "the authentication types that are declared: a standalone fact of the manifest, no outcome of a run")
(not-modelled AGT-101@d207b562dc74 "which CLI the agent is: a standalone fact, cannot conflict")
(clause AGT-36@c21cbeaf2240 (and up copilot own-cred) (credential-in-container none))
(clause AGT-37@f22603f74fa2 (and up copilot terminal) (ui terminal-cli))
(clause AGT-37@f22603f74fa2 (and up copilot terminal briefing task) (first-message briefing-task))
(clause AGT-37@f22603f74fa2 (and up copilot terminal briefing (not task)) (first-message briefing-wait))
(clause AGT-37@f22603f74fa2 (and up copilot terminal (not briefing) task) (first-message task))
(clause AGT-37@f22603f74fa2 (and up copilot terminal (not briefing) (not task)) (first-message none))
(clause AGT-87@98d5528e492b (and up copilot resumed kept) (conversation carried))
(clause AGT-87@98d5528e492b (and up copilot resumed (not kept)) (conversation new))
(clause AGT-38@99aae78c7e00 (and up copilot) (copilot-home mounted))
(clause AGT-39@468828093add (and up copilot) (kept-until-deleted yes))
(clause AGT-43@450272f10647 (and up copilot own-cred) (github-route declared) (route-allows listed-only))
(clause AGT-44@a8034298e7ee (and up copilot own-cred (= capi capi-named)) (api-route declared) (capi-upstream named))
(clause AGT-44@a8034298e7ee (and up copilot own-cred) (api-route declared))
(clause AGT-45@3bd4b4d87ad8 (and up copilot own-cred (not (= capi capi-named))) (capi-upstream default))
(clause AGT-46@fc255f0ad566 (and up copilot by-token) (route-credential token))
(clause AGT-46@fc255f0ad566 (and up copilot by-login) (route-credential login) (login-read within-2-s))
(clause AGT-47@228be3f99cec (and loaded copilot by-login (not login-ok)) (startup stops))
(clause AGT-48@1b899c1f3b9a (and up copilot own-cred) (container-env proxied))
(clause AGT-50@a3993d825397 (and up copilot by-plugin) (api-route none) (github-route none) (container-env none))
(not-modelled AGT-93@f5201885173d "which command signs in to Copilot and where its login lies: a standalone fact; a sign-in's outcome is the services'")
(clause AGT-95@ca92b5f4bcee (and up copilot (not resumed)) (home-from sandbox-alone))

; --- SECURITY.md: Agents › copilot -----------------------------------------------------------------------

(clause AGT-49@128095218c0d (and up copilot own-cred) (github-token-to copilot-only))
