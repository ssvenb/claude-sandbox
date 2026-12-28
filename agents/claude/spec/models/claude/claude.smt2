; The part of the model `agents` of before step 6.1 that is `agents/claude`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Agents › claude"
  "REQUIREMENTS.md: Agents › claude › MCP servers")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((ev-start) (ev-sign-in) (ev-forget)))   ; a run's start, or a hook outside a run
(declare-const event Event)
(declare-datatype Agent ((a-claude)))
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

; The claude agent's `mcp` setting.
(declare-const names-conn Bool)   ; it names a claude.ai connector
(declare-const mcp-bad Bool)      ; AGT-86's faults: its form, a clash of names
(declare-const mcp-missing Bool)  ; it names a connector that does not exist (AGT-32)
(declare-const list-fails Bool)   ; the host cannot list the user's claude.ai connectors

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
(define-fun own-stops () Bool claude-stops)   ; for a reason of the agent's own
(define-fun stops () Bool (or reg-bad has-bash own-stops other-stop))
(define-fun up () Bool (and start (not stops)))   ; the run went on: the agent's CLI is launched
(define-fun terminal () Bool (not chat))
(define-fun new-conversation () Bool (or (not resumed) (not kept)))
(define-fun has-login () Bool true)   ; the agent has a sign-in
(define-fun chat-alone () Bool false)              ; it runs in a chat alone
(assert (=> (not has-login) (not signed-in)))   ; no sign-in, so no login
(assert (=> (not has-login) (not login-ok)))
; An agent with a sign-in and no credential at all is refused by the agent settings' model.
(assert (=> (and has-login (not auth-set) (not signed-in) (not plugin-auth)) other-stop))
(assert (=> (not claude) (and (not names-conn) (not mcp-bad) (not mcp-missing) (not list-fails))))
(assert (=> (not names-conn) (not list-fails)))
(assert (=> mcp-missing names-conn))
(assert (=> (not resumed) (not kept)))
(assert (=> outside (and (not reg-bad) (not has-bash) (= req rq-none))))
(assert (=> (not (= req rq-none)) up))
(assert (=> (= req rq-login) (and claude by-login)))
(assert (=> (= req rq-none) (and (not lapsing) (not refresh-fails))))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome startup (stops) false)                          ; the start stops with an error message

(outcome credential (token login plugin) up)             ; what the agent's CLI runs with
(outcome api-route (declared none) up)                   ; the agent's route to its API
(outcome route-allows (listed-only) false)               ; the route's paths and methods
(outcome route-credential (token login key) (and up own-cred)) ; what the route adds
(outcome container-env (proxied none) up)                ; the agent's base URLs and placeholder token
(outcome credential-in-container (none) false)           ; what of the agent's credential enters it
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
(outcome system-prompt (briefing none) (and up claude terminal))
(outcome first-message (briefing-task briefing-wait task none) (and up has-login terminal))
(outcome conversation (carried new) (and up resumed (not (and chat-alone terminal)))) ; one that runs in a chat alone ends at once in a terminal
(outcome home-from (sandbox-alone) (and up has-login (not resumed))) ; what a new run's home holds: nothing of the user's own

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
