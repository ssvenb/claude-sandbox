; The agents' model (SPEC-34): one start of a run with the claude, copilot or deepseek agent, whichever
; driver started it, from loading the agent's agent.py to launching its CLI, with at most one request on
; one of its credential-proxy routes; or one of the agent's hooks that run outside a run (after a sign-in,
; once a run is deleted for good). Clauses read "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is the run's agent and what its configuration says (the profile's `auth`, the agent's
; login (whether somebody signed in to the agent), whether a plugin supplies the agent's credentials, the claude agent's `mcp` setting, the
; deepseek profile's `apiUrl`), what the run finds on this machine (the user's login, the copilot
; config.json, what GitHub names as the Copilot API, what DeepSeek Harness offers), how the run is started
; (in a terminal or as a chat, resumed or not, with a briefing or a task) and what the agent still keeps of
; the run's conversation. "Stop the start with an error message" is a stop: the run's container does not
; start. The claude agent's chat bridge's retries are the chat bridge's model (SPEC-35).
;
; The agent settings' model (SPEC-29) holds the requirements the agents share with Settings: which
; credential runs (SET-03, SET-09, SET-43, SET-44, SET-70), the refusals of SET-04, SET-10, the
; run's agent, model and effort. Here those refusals are `other-stop`, a stop of another model.

(sections
  "REQUIREMENTS.md: Agents"
  "REQUIREMENTS.md: Agents › The agent interface"
  "REQUIREMENTS.md: Agents › claude"
  "REQUIREMENTS.md: Agents › claude › MCP servers"
  "REQUIREMENTS.md: Agents › copilot"
  "REQUIREMENTS.md: Agents › deepseek"
  "SECURITY.md: Agents › copilot"
  "SECURITY.md: Agents › deepseek")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((ev-start) (ev-sign-in) (ev-forget)))   ; a run's start, or a hook outside a run
(declare-const event Event)
(declare-datatype Agent ((a-claude) (a-copilot) (a-deepseek)))
(declare-const agent Agent)

; The agent interface.
(declare-const reg-bad Bool)      ; agent.py has no register(api), or it or a home or host hook raises or dies
(declare-const has-bash Bool)     ; the agent has a home.sh, host.sh, after-sign-in.sh or forget-run.sh
(declare-const registered Bool)   ; outside a run: the agent registered hooks of the event's kind
(declare-const hook-fails Bool)   ; outside a run: one of those hooks raises

; Its credentials.
(declare-const auth-set Bool)     ; the run's profile's `auth` names a token of the agent's type
(declare-const signed-in Bool)   ; the agent service keeps a login of the agent, from a sign-in on the dashboard (with a sign-in alone)
(declare-const plugin-auth Bool)  ; a plugin supplies the agent's credentials (agent_auth_provide)
(declare-const login-ok Bool)     ; that login is complete: it has what the agent's requirements name
(declare-const other-stop Bool)   ; a stop of another model's (the agent settings', a plugin's)

; The claude agent's `mcp` setting.
(declare-const names-conn Bool)   ; it names a claude.ai connector
(declare-const mcp-bad Bool)      ; AGT-86's faults: its form, a clash of names
(declare-const mcp-missing Bool)  ; it names a connector that does not exist (AGT-32)
(declare-const list-fails Bool)   ; the host cannot list the user's claude.ai connectors

; The copilot agent's home and Copilot API.
(declare-datatype Capi ((capi-named) (capi-foreign) (capi-unknown)))  ; what GitHub names as the Copilot API:
(declare-const capi Capi)         ; an https host under githubcopilot.com, another, or nothing the host could ask

; The deepseek agent.
(declare-const url-bad Bool)      ; the profile's `apiUrl` is not an http or https URL
(declare-const offered Bool)      ; DeepSeek Harness offers a model of the name AGT-56 gives

; How the run is started.
(declare-const chat Bool)         ; run.sh --chat (a web chat); else in a terminal
(declare-const resumed Bool)
(declare-const kept Bool)         ; the agent still has the run's conversation (transcript, session)
(declare-const briefing Bool)     ; the run has a briefing
(declare-const task Bool)         ; run.sh --task gave a task

; One request on one of the claude agent's routes, where the run went on.
(declare-datatype Req ((rq-none) (rq-login)))  ; none, or on `anthropic` with the login
(declare-const req Req)
(declare-const lapsing Bool)      ; the access token has lapsed or lapses within 5 minutes
(declare-const refresh-fails Bool) ; the refresh of the login fails (AGT-91)

(define-fun claude () Bool (= agent a-claude))
(define-fun copilot () Bool (= agent a-copilot))
(define-fun deepseek () Bool (= agent a-deepseek))
(define-fun start () Bool (= event ev-start))
(define-fun outside () Bool (not start))
(define-fun loaded () Bool (and start (not reg-bad) (not has-bash)))   ; the agent's hooks run

; Which credential the agent runs with.
(define-fun by-token () Bool auth-set)
(define-fun by-login () Bool (and (not auth-set) signed-in))
(define-fun by-plugin () Bool (and (not auth-set) (not signed-in) plugin-auth))
(define-fun own-cred () Bool (or by-token by-login))

(define-fun claude-stops () Bool
  (and claude (or mcp-bad mcp-missing (and names-conn (or (not login-ok) list-fails)) (and by-login (not login-ok)))))
(define-fun copilot-stops () Bool (and copilot by-login (not login-ok)))
(define-fun deepseek-stops () Bool (and deepseek (or url-bad (and (not auth-set) (not plugin-auth)))))
(define-fun own-stops () Bool (or claude-stops copilot-stops deepseek-stops))   ; for a reason of the agent's own
(define-fun stops () Bool (or reg-bad has-bash own-stops other-stop))
(define-fun up () Bool (and start (not stops)))   ; the run went on: the agent's CLI is launched
(define-fun terminal () Bool (not chat))
(define-fun new-conversation () Bool (or (not resumed) (not kept)))

(define-fun has-login () Bool (or claude copilot))   ; the agent has a sign-in
(define-fun chat-alone () Bool deepseek)              ; it runs in a chat alone
(assert (=> (not has-login) (not signed-in)))   ; no sign-in, so no login
(assert (=> (not has-login) (not login-ok)))
; An agent with a sign-in and no credential at all is refused by the agent settings' model.
(assert (=> (and has-login (not auth-set) (not signed-in) (not plugin-auth)) other-stop))
(assert (=> (not claude) (and (not names-conn) (not mcp-bad) (not mcp-missing) (not list-fails))))
(assert (=> (not names-conn) (not list-fails)))
(assert (=> mcp-missing names-conn))
(assert (=> (not copilot) (= capi capi-unknown)))
(assert (=> (not deepseek) (and (not url-bad) offered)))
(assert (=> (not resumed) (not kept)))
(assert (=> outside (and (not reg-bad) (not has-bash) (= req rq-none))))
(assert (=> start (and (not registered) (not hook-fails))))
(assert (=> (not registered) (not hook-fails)))
(assert (=> (not (= req rq-none)) up))
(assert (=> (= req rq-login) (and claude by-login)))
(assert (=> (= req rq-none) (and (not lapsing) (not refresh-fails))))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome startup (stops) false)                          ; the start stops with an error message
(outcome hooks-from (register) false)                    ; where the agent's host hooks come from
(outcome home-hooks (before-plugins) false)              ; when on_home hooks run
(outcome host-hooks (after-plugins) false)               ; when on_start hooks run
(outcome event-hooks (run) (and outside registered))     ; the agent's after-sign-in or forget-run hooks
(outcome hook-report (failed) false)                     ; what the sandbox says of a failed one
(outcome event-result (signed-in run-deleted) false)     ; the sign-in, the run's deletion, either way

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

(outcome connectors (reached none) (and up claude))      ; the user's claude.ai connectors the run reaches
(outcome connectors-listed (with-login) false)           ; the host lists the connectors
(outcome connector-entry (proxied-with-session) false)   ; a connector's entry in the run's config
(outcome connector-route (to-mcp-proxy) false)           ; the claude-connectors route
(outcome container-lists (no) false)                     ; Claude Code in the container lists connectors
(outcome claude-json (listed-only) false)                ; the run's ~/.claude.json's MCP servers
(outcome login-answer (sign-in-again) (and up (= req rq-login) lapsing refresh-fails))
(outcome refresh (refreshed) (and up (= req rq-login) lapsing))

(outcome ui (terminal-cli bridge refused) (and up (or terminal chat-alone)))
(outcome exit (status-1) false)
(outcome system-prompt (briefing none) (and up claude terminal))
(outcome first-message (briefing-task briefing-wait task none) (and up has-login terminal))
(outcome conversation (carried new) (and up resumed (not (and chat-alone terminal)))) ; one that runs in a chat alone ends at once in a terminal
(outcome copilot-home (mounted) false)                   ; the run's home copy, at ~/.copilot
(outcome home-from (sandbox-alone) (and up has-login (not resumed))) ; what a new run's home holds: nothing of the user's own
(outcome history (not-replayed) false)
(outcome model (named dsh-default) (and up deepseek chat new-conversation))
(outcome model-warning (shown) false)
(outcome harness-config (approve-all-no-telemetry) false)
(outcome briefing-as (user-global-instructions) false)

(outcome kept-until-deleted (yes) false)                 ; the run's sessions or dsh home, on the host

; --- REQUIREMENTS.md: Agents -----------------------------------------------------------------------------

(not-modelled AGT-01@008ce5d9a042 "one agent per container, the run's agent: SET-48 and SET-54's choice, in the agent settings' model; no outcome here")
(not-modelled AGT-03@1775dd99f63b "the agents shipped, a standalone fact, cannot conflict")
(not-modelled AGT-04@a5b6485d70e9 "what the image holds, the image build's (SPEC-27): no outcome of a run's start")
(not-modelled AGT-05@9c737c03f577 "a consequence of INST-33's tags, in the image build's model")
(not-modelled AGT-89@8405b74d1e6c "how the run's container is started (an init process as its PID 1): a standalone fact, no outcome of a run's start")

; --- REQUIREMENTS.md: Agents › The agent interface -------------------------------------------------------

(clause AGT-74@73762af002e3 loaded (hooks-from register))
(clause AGT-75@e72d87f18e89 loaded (home-hooks before-plugins))
(clause AGT-76@1b20b1e2b23c loaded (host-hooks after-plugins))
(not-modelled AGT-77@d9583e024e9c "the helpers the hooks are handed, PLG-21's: a standalone fact, cannot conflict")
(clause AGT-78@119daf366c28 (and (= event ev-sign-in) registered) (event-hooks run))
(clause AGT-79@d7855819d575 (and (= event ev-forget) registered) (event-hooks run))
(clause AGT-80@de621560d9ae (and start reg-bad) (startup stops))
(clause AGT-81@69950881aa33 (and outside hook-fails) (hook-report failed))
(clause AGT-81@69950881aa33 (and (= event ev-sign-in) hook-fails) (event-result signed-in))
(clause AGT-81@69950881aa33 (and (= event ev-forget) hook-fails) (event-result run-deleted))
(not-modelled AGT-82@c20190fe1ea2 "what the checkout's agents hold, a standalone fact; AGT-83 is what the sandbox does where one has more")
(clause AGT-83@5416654475d5 (and start has-bash) (startup stops))
(not-modelled AGT-92@afe568d908ab "what a manifest may declare of a sign-in: a standalone fact of the manifests, checked by their test")

; --- REQUIREMENTS.md: Agents › claude --------------------------------------------------------------------

(clause AGT-06@936278435bb9 (and up claude by-token) (credential token))
(clause AGT-06@936278435bb9 (and up claude by-login) (credential login))
(clause AGT-06@936278435bb9 (and up claude by-plugin) (credential plugin))
(not-modelled AGT-97@b9145a054217 "the authentication types that are declared: a standalone fact of the manifest, no outcome of a run")
(not-modelled AGT-100@c0129fa51bf0 "which CLI the agent is: a standalone fact, cannot conflict")
(clause AGT-08@f95e2d9a337b (and up claude own-cred) (credential-in-container none))
(clause AGT-09@63c044652e4f (and up claude terminal) (ui terminal-cli))
(clause AGT-09@63c044652e4f (and up claude terminal briefing) (system-prompt briefing))
(clause AGT-09@63c044652e4f (and up claude terminal (not briefing)) (system-prompt none))
(clause AGT-09@63c044652e4f (and up claude terminal task) (first-message task))
(clause AGT-09@63c044652e4f (and up claude terminal (not task)) (first-message none))
(clause AGT-84@96bdcedd5b9f (and up claude resumed kept) (conversation carried))
(clause AGT-84@96bdcedd5b9f (and up claude new-conversation) (conversation new))
(clause AGT-10@12171b6ebc5d (and up claude own-cred) (api-route declared) (route-allows listed-only))
(clause AGT-11@95830801cd7e (and up claude by-token) (route-credential token))
(clause AGT-11@95830801cd7e (and up claude by-login) (route-credential login))
(clause AGT-12@7b1f53c9abe1 (and up (= req rq-login) lapsing) (refresh refreshed))
(clause AGT-13@35db9ee91c03 (and up claude by-login) (login-read within-2-s))
(not-modelled AGT-90@cc54d34a9f42 "the User-Agent the host side sends: how its requests look, no outcome of a run")
(clause AGT-91@c83165122245 (and up (= req rq-login) lapsing refresh-fails) (login-answer sign-in-again))
(clause AGT-14@36c2943a7dce (and up claude own-cred) (container-env proxied))
(clause AGT-15@51cf5f5600b7 (and up claude by-plugin) (api-route none) (container-env none))
(clause AGT-85@833a0cd5eea1 (and loaded claude by-login (not login-ok)) (startup stops))
(clause AGT-94@fa340c40e7a0 (and up claude (not resumed)) (home-from sandbox-alone))
(not-modelled AGT-96@e2f65081d01e "where the run's home copy is mounted: a standalone fact, cannot conflict")

; --- REQUIREMENTS.md: Agents › claude › MCP servers ------------------------------------------------------

(clause AGT-16@6bad8c2e4d2d (and up claude names-conn) (connectors reached))
(clause AGT-16@6bad8c2e4d2d (and up claude (not names-conn)) (connectors none))
(not-modelled AGT-17@3d747b3d60a8 "the setting's scope, the configuration's: a standalone fact, cannot conflict")
(clause AGT-18@d8d4a509462b (and up claude (not names-conn)) (connectors none) (claude-json listed-only))
(not-modelled AGT-19@6bb179bb103c "the settings form's lists, the web UI's: no outcome of a run")
(not-modelled AGT-20@7e3f997fdab8 "how the list names a connector: what names-conn means")
(clause AGT-21@d4694cc55ae4 (and loaded claude names-conn) (connectors-listed with-login))
(clause AGT-22@f100b61a860c (and loaded claude names-conn (or (not login-ok) list-fails)) (startup stops))
(clause AGT-23@53abba299f21 (and up claude names-conn) (connector-entry proxied-with-session))
(clause AGT-25@807d17c8b147 (and up claude names-conn) (connector-route to-mcp-proxy))
(clause AGT-26@59f9966929e0 (and up claude) (container-lists no))
(clause AGT-31@5350298181b8 (and up claude) (claude-json listed-only))
(waive redundancy AGT-16@6bad8c2e4d2d "where the setting is unset, AGT-18 says it too, for readers; AGT-16 is the rule")
(waive redundancy AGT-18@d8d4a509462b "AGT-16 and AGT-31 say it too; AGT-18 spells out the unset case for readers")
(clause AGT-32@aa7c672817a8 (and loaded claude mcp-missing) (startup stops))
(clause AGT-86@ec55a908edcc (and loaded claude mcp-bad) (startup stops))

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
(not-modelled AGT-93@ed1341995337 "which command signs in to Copilot and where its login lies: a standalone fact; a sign-in's outcome is the services'")
(clause AGT-95@ca92b5f4bcee (and up copilot (not resumed)) (home-from sandbox-alone))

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

; --- SECURITY.md: Agents › copilot -----------------------------------------------------------------------

(clause AGT-49@128095218c0d (and up copilot own-cred) (github-token-to copilot-only))

; --- SECURITY.md: Agents › deepseek ----------------------------------------------------------------------

(clause AGT-65@f6bffe73b5c0 (and up deepseek auth-set) (credential-in-container none))
(not-modelled SEC-145@7370a61a0b94 "where the models are asked for: a standalone fact, no outcome of a start")
