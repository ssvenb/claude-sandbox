; The agents' model (SPEC-34): one start of a run with the claude, copilot or deepseek agent, whichever
; driver started it, from loading the agent's agent.py to launching its CLI, with at most one request on
; one of its credential-proxy routes; or one of the agent's hooks that run outside a run (after a sign-in,
; once a run is deleted for good). Clauses read "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is the run's agent and what its configuration says (the profile's `auth`, the agent's
; `homeMount`, whether a plugin supplies the agent's credentials, the claude agent's `mcp` setting, the
; deepseek profile's `apiUrl`), what the run finds on this machine (the user's login, the copilot
; config.json, what GitHub names as the Copilot API, what DeepSeek Harness offers), how the run is started
; (in a terminal or as a chat, resumed or not, with a briefing or a task) and what the agent still keeps of
; the run's conversation. "Stop the start with an error message" is a stop: the run's container does not
; start. The claude agent's chat bridge's retries are the chat bridge's model (SPEC-35).
;
; The agent settings' model (SPEC-29) holds the requirements the agents share with Settings: which
; credential runs (SET-03, SET-09, SET-43, SET-44, SET-70), the refusals of SET-04, SET-10 and SET-68, the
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
(declare-const home-mount Bool)   ; `.agents["<agent>"].homeMount` is on (claude, copilot)
(declare-const plugin-auth Bool)  ; a plugin supplies the agent's credentials (agent_auth_provide)
(declare-const login-ok Bool)     ; claude: .credentials.json holds a login; copilot: config.json a plain-text one
(declare-const other-stop Bool)   ; a stop of another model's (SET-04, SET-10, SET-68, a plugin's)

; The claude agent's `mcp` setting.
(declare-const names-conn Bool)   ; it names a claude.ai connector
(declare-const names-srv Bool)    ; it names an MCP server of the user's Claude config
(declare-const srv-remote Bool)   ; the server it names is remote (http, sse); else stdio
(declare-const mcp-bad Bool)      ; AGT-86's faults: its form, a server of no known kind, a clash of names
(declare-const mcp-missing Bool)  ; it names a connector or server that does not exist (AGT-32)
(declare-const list-fails Bool)   ; the host cannot list the user's claude.ai connectors

; The copilot agent's home and Copilot API.
(declare-const config-present Bool) ; the user's ~/.copilot holds a config.json
(declare-const config-bad Bool)   ; that config.json is not a JSON object (comment lines aside)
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
(declare-datatype Req ((rq-none) (rq-login) (rq-mcp)))  ; none, on `anthropic` with the login, on an `mcp-<name>`
(declare-const req Req)
(declare-const lapsing Bool)      ; the access token has lapsed or lapses within 5 minutes
(declare-const has-refresh Bool)  ; the user's Claude Code keeps a refresh token for it
(declare-const refresh-fails Bool) ; the refresh fails (an MCP server's, AGT-29, or the login's, AGT-91)

(define-fun claude () Bool (= agent a-claude))
(define-fun copilot () Bool (= agent a-copilot))
(define-fun deepseek () Bool (= agent a-deepseek))
(define-fun start () Bool (= event ev-start))
(define-fun outside () Bool (not start))
(define-fun loaded () Bool (and start (not reg-bad) (not has-bash)))   ; the agent's hooks run

; Which credential the agent runs with (AGT-06, AGT-33, AGT-52).
(define-fun by-token () Bool auth-set)
(define-fun by-login () Bool (and (not auth-set) home-mount))
(define-fun by-plugin () Bool (and (not auth-set) (not home-mount) plugin-auth))
(define-fun own-cred () Bool (or by-token by-login))

(define-fun claude-stops () Bool
  (and claude (or mcp-bad mcp-missing (and names-conn (or (not login-ok) list-fails)) (and by-login (not login-ok)))))
(define-fun copilot-stops () Bool (and copilot by-login (not login-ok)))
(define-fun deepseek-stops () Bool (and deepseek (or url-bad (and (not auth-set) (not plugin-auth)))))
(define-fun stops () Bool (or reg-bad has-bash claude-stops copilot-stops deepseek-stops other-stop))
(define-fun up () Bool (and start (not stops)))   ; the run went on: the agent's CLI is launched
(define-fun terminal () Bool (not chat))
(define-fun new-conversation () Bool (or (not resumed) (not kept)))

(assert (=> deepseek (and (not home-mount) (not login-ok))))   ; no homeMount, no login on this machine
; SET-04 and SET-10: claude and copilot with no credential at all are refused there.
(assert (=> (and (or claude copilot) (not auth-set) (not home-mount) (not plugin-auth)) other-stop))
(assert (=> (not claude) (and (not names-conn) (not names-srv) (not mcp-bad) (not mcp-missing) (not list-fails))))
(assert (=> (not names-conn) (not list-fails)))
(assert (=> (not names-srv) (not srv-remote)))
(assert (=> mcp-missing (or names-conn names-srv)))
(assert (=> (not copilot) (and (not config-present) (= capi capi-unknown))))
(assert (=> (not config-present) (not config-bad)))
(assert (=> (not deepseek) (and (not url-bad) offered)))
(assert (=> (and claude kept) home-mount))    ; the transcript lives in the run's copy of ~/.claude
(assert (=> (not resumed) (not kept)))
(assert (=> outside (and (not reg-bad) (not has-bash) (= req rq-none))))
(assert (=> start (and (not registered) (not hook-fails))))
(assert (=> (not registered) (not hook-fails)))
(assert (=> (not (= req rq-none)) up))
(assert (=> (= req rq-login) (and claude by-login)))
(assert (=> (= req rq-mcp) (and claude names-srv srv-remote)))
(assert (=> (= req rq-login) has-refresh))    ; a login holds a refresh token (AGT-85)
(assert (=> (= req rq-none) (and (not lapsing) (not has-refresh) (not refresh-fails))))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome startup (stops) false)                          ; the start stops with an error message
(outcome hooks-from (register) false)                    ; where the agent's host hooks come from
(outcome home-hooks (before-plugins) false)              ; when on_home hooks run
(outcome host-hooks (after-plugins) false)               ; when on_start hooks run
(outcome event-hooks (run) (and outside registered))     ; the agent's after-sign-in or forget-run hooks
(outcome hook-report (failed) false)                     ; what the sandbox says of a failed one
(outcome event-result (signed-in run-deleted) false)     ; the sign-in, the run's deletion, either way

(outcome credential (token login plugin) up)             ; what the agent's CLI runs with
(outcome api-route (declared none) up)                   ; anthropic, copilot-api or deepseek route
(outcome github-route (declared none) (and up copilot))  ; the copilot agent's github route
(outcome route-allows (listed-only) false)               ; the route's paths and methods
(outcome route-credential (token login key) (and up own-cred)) ; what the route adds
(outcome container-env (proxied none) up)                ; the agent's base URLs and placeholder token
(outcome credential-in-container (none) false)           ; what of the agent's credential enters it
(outcome github-token-to (copilot-only) false)           ; where the user's GitHub token is sent
(outcome capi-upstream (named default) (and up copilot own-cred)) ; the copilot-api route's upstream
(outcome login-read (within-2-s) false)                  ; from when a changed login goes with a route's requests

(outcome connectors (reached none) (and up claude))      ; the user's claude.ai connectors the run reaches
(outcome servers (reached none) (and up claude))         ; the user's Claude config's MCP servers it reaches
(outcome server-runs (via-route in-container) (and up claude names-srv)) ; where a server the run reaches is
(outcome server-env (given) false)                       ; a stdio server's env, to the agent
(outcome connectors-listed (with-login) false)           ; the host lists the connectors
(outcome connector-entry (proxied-with-session) false)   ; a connector's entry in the run's config
(outcome connector-route (to-mcp-proxy) false)           ; the claude-connectors route
(outcome container-lists (no) false)                     ; Claude Code in the container lists connectors
(outcome claude-json (listed-only) false)                ; the run's ~/.claude.json's MCP servers
(outcome login-answer (sign-in-again) (and up (= req rq-login) lapsing refresh-fails))
(outcome refresh (refreshed sent-as-is) (and up (or (and (= req rq-login) lapsing) (and (= req rq-mcp) lapsing has-refresh))))

(outcome ui (terminal-cli bridge refused) (and up (or terminal deepseek)))
(outcome exit (status-1) false)
(outcome system-prompt (briefing none) (and up claude terminal))
(outcome first-message (briefing-task briefing-wait task none) (and up (or claude copilot) terminal))
(outcome conversation (carried new) (and up resumed (not (and deepseek terminal)))) ; a deepseek run in a terminal ends at once (AGT-55)
(outcome history (not-replayed) false)
(outcome model (named dsh-default) (and up deepseek chat new-conversation))
(outcome model-warning (shown) false)
(outcome harness-config (approve-all-no-telemetry) false)
(outcome briefing-as (user-global-instructions) false)

(outcome copilot-home (mounted) false)                   ; the run's copy of ~/.copilot
(outcome kept-until-deleted (yes) false)                 ; the run's sessions or dsh home, on the host
(outcome copied-back (nothing) false)
(outcome config-json (stripped left-out) (and up copilot home-mount config-present))
(outcome config-warning (shown) false)

; --- REQUIREMENTS.md: Agents -----------------------------------------------------------------------------

(not-modelled AGT-01@008ce5d9a042 "one agent per container, the run's agent: SET-48 and SET-54's choice, in the agent settings' model; no outcome here")
(not-modelled AGT-03@6fc3db2c8530 "the agents shipped, a standalone fact, cannot conflict")
(not-modelled AGT-04@a5b6485d70e9 "what the image holds, the image build's (SPEC-27): no outcome of a run's start")
(not-modelled AGT-05@9c737c03f577 "a consequence of INST-33's tags, in the image build's model")
(not-modelled AGT-89@8405b74d1e6c "how the run's container is started (an init process as its PID 1): a standalone fact, no outcome of a run's start")

; --- REQUIREMENTS.md: Agents › The agent interface -------------------------------------------------------

(clause AGT-74@73762af002e3 loaded (hooks-from register))
(clause AGT-75@e72d87f18e89 loaded (home-hooks before-plugins))
(clause AGT-76@1b20b1e2b23c loaded (host-hooks after-plugins))
(not-modelled AGT-77@93ac70bf610c "the helpers the hooks are handed, PLG-21's: a standalone fact, cannot conflict")
(clause AGT-78@119daf366c28 (and (= event ev-sign-in) registered) (event-hooks run))
(clause AGT-79@d7855819d575 (and (= event ev-forget) registered) (event-hooks run))
(clause AGT-80@de621560d9ae (and start reg-bad) (startup stops))
(clause AGT-81@69950881aa33 (and outside hook-fails) (hook-report failed))
(clause AGT-81@69950881aa33 (and (= event ev-sign-in) hook-fails) (event-result signed-in))
(clause AGT-81@69950881aa33 (and (= event ev-forget) hook-fails) (event-result run-deleted))
(not-modelled AGT-82@c20190fe1ea2 "what the checkout's agents hold, a standalone fact; AGT-83 is what the sandbox does where one has more")
(clause AGT-83@5416654475d5 (and start has-bash) (startup stops))

; --- REQUIREMENTS.md: Agents › claude --------------------------------------------------------------------

(clause AGT-06@abb5bc69fda0 (and up claude by-token) (credential token))
(clause AGT-06@abb5bc69fda0 (and up claude by-login) (credential login))
(clause AGT-06@abb5bc69fda0 (and up claude by-plugin) (credential plugin))
(clause AGT-08@ee61e909111d (and up claude own-cred) (credential-in-container none))
(clause AGT-09@63c044652e4f (and up claude terminal) (ui terminal-cli))
(clause AGT-09@63c044652e4f (and up claude terminal briefing) (system-prompt briefing))
(clause AGT-09@63c044652e4f (and up claude terminal (not briefing)) (system-prompt none))
(clause AGT-09@63c044652e4f (and up claude terminal task) (first-message task))
(clause AGT-09@63c044652e4f (and up claude terminal (not task)) (first-message none))
(clause AGT-84@a2ec3a5cd25c (and up claude resumed kept) (conversation carried))
(clause AGT-84@a2ec3a5cd25c (and up claude new-conversation) (conversation new))
(clause AGT-10@3dc9c514f3da (and up claude own-cred) (api-route declared) (route-allows listed-only))
(clause AGT-11@f7997fc6a62d (and up claude by-token) (route-credential token))
(clause AGT-11@f7997fc6a62d (and up claude by-login) (route-credential login))
(clause AGT-12@83e049a5573c (and up (= req rq-login) lapsing) (refresh refreshed))
(clause AGT-13@ec850342573c (and up claude by-login) (login-read within-2-s))
(not-modelled AGT-90@17c894e205e9 "the User-Agent the host side sends: how its requests look, no outcome of a run")
(clause AGT-91@8a1454631f2f (and up (= req rq-login) lapsing refresh-fails) (login-answer sign-in-again))
(clause AGT-14@36c2943a7dce (and up claude own-cred) (container-env proxied))
(clause AGT-15@836f150b788f (and up claude by-plugin) (api-route none) (container-env none))
(clause AGT-85@894026f7ee00 (and loaded claude by-login (not login-ok)) (startup stops))

; --- REQUIREMENTS.md: Agents › claude › MCP servers ------------------------------------------------------

(clause AGT-16@b8bbc7bd432f (and up claude names-conn) (connectors reached))
(clause AGT-16@b8bbc7bd432f (and up claude (not names-conn)) (connectors none))
(clause AGT-16@b8bbc7bd432f (and up claude names-srv) (servers reached))
(clause AGT-16@b8bbc7bd432f (and up claude (not names-srv)) (servers none))
(not-modelled AGT-17@3d747b3d60a8 "the setting's scope, the configuration's: a standalone fact, cannot conflict")
(clause AGT-18@533a2ec48789 (and up claude (not names-conn) (not names-srv)) (connectors none) (servers none) (claude-json listed-only))
(not-modelled AGT-19@09c22c7bf615 "the settings form's lists, the web UI's: no outcome of a run")
(not-modelled AGT-20@7e3f997fdab8 "how the list names a connector: what names-conn means")
(clause AGT-21@413e67068750 (and loaded claude names-conn) (connectors-listed with-login))
(clause AGT-22@2cc85ce6049a (and loaded claude names-conn (or (not login-ok) list-fails)) (startup stops))
(clause AGT-23@53abba299f21 (and up claude names-conn) (connector-entry proxied-with-session))
(clause AGT-25@6bf7c11add42 (and up claude names-conn) (connector-route to-mcp-proxy))
(clause AGT-26@59f9966929e0 (and up claude) (container-lists no))
(not-modelled AGT-27@be642a34e351 "where the list's servers are looked up: what names-srv and mcp-missing mean")
(clause AGT-28@f6da9ab4f2bc (and up claude names-srv srv-remote) (server-runs via-route))
(clause AGT-29@0c1f761e3997 (and up (= req rq-mcp) lapsing has-refresh (not refresh-fails)) (refresh refreshed))
(clause AGT-29@0c1f761e3997 (and up (= req rq-mcp) lapsing has-refresh refresh-fails) (refresh sent-as-is))
(clause AGT-30@2c6ff08c2ad9 (and up claude names-srv (not srv-remote)) (server-runs in-container))
(clause AGT-51@ac8c7243c755 (and up claude names-srv (not srv-remote)) (server-env given))
(clause AGT-31@2cf717d688cf (and up claude) (claude-json listed-only))
(waive redundancy AGT-18@533a2ec48789 "AGT-16 and AGT-31 say it too; AGT-18 spells out the unset case for readers")
(clause AGT-32@13e8f5f3944d (and loaded claude mcp-missing) (startup stops))
(clause AGT-86@60495542c364 (and loaded claude mcp-bad) (startup stops))

; --- REQUIREMENTS.md: Agents › copilot -------------------------------------------------------------------

(clause AGT-33@6179fa79ced3 (and up copilot by-token) (credential token))
(clause AGT-33@6179fa79ced3 (and up copilot by-login) (credential login))
(clause AGT-33@6179fa79ced3 (and up copilot by-plugin) (credential plugin))
(clause AGT-36@6152e9a7d22a (and up copilot own-cred) (credential-in-container none))
(clause AGT-37@f22603f74fa2 (and up copilot terminal) (ui terminal-cli))
(clause AGT-37@f22603f74fa2 (and up copilot terminal briefing task) (first-message briefing-task))
(clause AGT-37@f22603f74fa2 (and up copilot terminal briefing (not task)) (first-message briefing-wait))
(clause AGT-37@f22603f74fa2 (and up copilot terminal (not briefing) task) (first-message task))
(clause AGT-37@f22603f74fa2 (and up copilot terminal (not briefing) (not task)) (first-message none))
(clause AGT-87@98d5528e492b (and up copilot resumed kept) (conversation carried))
(clause AGT-87@98d5528e492b (and up copilot resumed (not kept)) (conversation new))
(clause AGT-38@24f4759948b2 (and up copilot home-mount) (copilot-home mounted))
(clause AGT-39@54f8a903a475 (and up copilot home-mount) (kept-until-deleted yes))
(clause AGT-40@8cdf051feea7 (and up copilot home-mount) (copied-back nothing))
(clause AGT-42@5fcfa9a75c75 (and up copilot home-mount config-bad) (config-json left-out) (config-warning shown))
(clause AGT-43@02577ab3c4ca (and up copilot own-cred) (github-route declared) (route-allows listed-only))
(clause AGT-44@a9ddca02c318 (and up copilot own-cred (= capi capi-named)) (api-route declared) (capi-upstream named))
(clause AGT-44@a9ddca02c318 (and up copilot own-cred) (api-route declared))
(clause AGT-45@3bd4b4d87ad8 (and up copilot own-cred (not (= capi capi-named))) (capi-upstream default))
(clause AGT-46@f91ba3d2fa7c (and up copilot by-token) (route-credential token))
(clause AGT-46@f91ba3d2fa7c (and up copilot by-login) (route-credential login) (login-read within-2-s))
(clause AGT-47@f48adddde519 (and loaded copilot by-login (not login-ok)) (startup stops))
(clause AGT-48@1b899c1f3b9a (and up copilot own-cred) (container-env proxied))
(clause AGT-50@53af1212a59a (and up copilot by-plugin) (api-route none) (github-route none) (container-env none))

; --- REQUIREMENTS.md: Agents › deepseek ------------------------------------------------------------------

(clause AGT-52@50ec3fbc30e9 (and up deepseek auth-set) (credential token))
(clause AGT-52@50ec3fbc30e9 (and up deepseek (not auth-set) plugin-auth) (credential plugin))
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

(clause AGT-41@fc866865475e (and up copilot home-mount config-present (not config-bad)) (config-json stripped))
(clause AGT-49@128095218c0d (and up copilot own-cred) (github-token-to copilot-only))

; --- SECURITY.md: Agents › deepseek ----------------------------------------------------------------------

(clause AGT-65@d93ee8504167 (and up deepseek auth-set) (credential-in-container none))
