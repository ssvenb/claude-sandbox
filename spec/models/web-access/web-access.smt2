; The web UI's access and served tools' model (SPEC-39): how the web UI's server is installed and
; started, what the web server in front of it answers itself, who may reach either and what the web UI's
; server answers, the Google sign-in in front of both with the sessions'
; demo servers behind it, the dashboard's check of an agent's sign-in, a plugin's page server of a run, and the development
; server, as clauses "condition over situation variables → outcome values". FORMAL_MODEL.md says how
; it is read.
;
; A situation is one event (`ev`) and what it meets: the web server's image's build, a build in web/, a start
; of serve.sh, one request to the web UI (in the stack to its web server, which may pass it on to the web
; UI server; else to a web UI server started from a checkout), a run of install.sh for a sign-in or with a flag
; that goes with it, one sign-in check of the dashboard, a sign-in on the dashboard that succeeded, a
; click on its button, a session's page going away, a run's last session deleted, a run's page server of a plugin started, a connection to the
; web UI's container that does not come from the web server's (SEC-127) or to the web server's, behind the sign-in, not from the sign-in's (SEC-133), and one request to the development server. The server's own start (its flags and checks) stays in the situation of a
; request, as the start that succeeded. Where a server "listens" on what, the model decides only for a
; start that went on (WEB-02, WEB-03, WEB-144, WEB-255 against the stops of WEB-08, WEB-245, WEB-13), as different outcomes, so a stop never meets them.

(sections
  "REQUIREMENTS.md: Web UI › Installation and launch"
  "REQUIREMENTS.md: Web UI › Google sign-in"
  "REQUIREMENTS.md: Web UI › Demo servers behind sign-in"
  "REQUIREMENTS.md: Web UI › Claude sign-in state"
  "REQUIREMENTS.md: Web UI › VS Code"
  "REQUIREMENTS.md: Web UI › Development server"
  "SECURITY.md: Web UI › Installation and launch"
  "SECURITY.md: Web UI › Network exposure"
  "SECURITY.md: Web UI › Google sign-in"
  "SECURITY.md: Web UI › Demo servers behind sign-in"
  "SECURITY.md: Web UI › VS Code"
  "SECURITY.md: Web UI › Development server")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Ev ((e-image) (e-build) (e-serve) (e-request) (e-oauth) (e-check) (e-signed-in)
                      (e-click) (e-leave) (e-delete) (e-vsc-start) (e-dev) (e-run-net) (e-web-net)))
(declare-const ev Ev)

; A start of serve.sh and the server's own checks; for a request, the start that succeeded.
(declare-const uv Bool)           ; uv is installed
(declare-const venv Bool)         ; the checkout has its uv environment
(declare-const sync-fails Bool)   ; uv sync fails
(declare-const port-given Bool)   ; --port N
(declare-const bind-given Bool)   ; --bind HOST
(declare-const off-lo Bool)       ; HOST is not loopback (or a name that resolves to no address)
(declare-const bind-other Bool)   ; HOST is none of 127.0.0.1, ::1 and localhost (WEB-242: ::1 counts as loopback)
(declare-const insecure Bool)     ; --insecure-no-login
(declare-const allow-given Bool)  ; some --allow-host NAME
(declare-const allow-dot Bool)    ; some --allow-host .<host>
(declare-const built Bool)        ; web/dist holds the built pages
(declare-const deps-ok Bool)      ; every plugin web part's own dependencies install as its lock file pins them (WEB-289, WEB-291)
(declare-const stack Bool)        ; the web UI is the stack's: a request comes to the web server, not to a web UI server started from a checkout
(declare-const path-ok Bool)      ; the request's path is a valid one (WEB-340)
(declare-const driver-up Bool)    ; the web UI server answers the web server (WEB-342)
(declare-const subdomains Bool)   ; the web UI is behind the sign-in (SANDBOX_WEB_SUBDOMAINS=1)

; One request to the web UI: its Host (without its port), Origin and path.
(declare-datatype HostKind (
  (hk-local)     ; 127.0.0.1, localhost or [::1]
  (hk-machine)   ; the host name, <host name>.local, the --bind name or address, an IPv4 address of 0.0.0.0's
  (hk-listed)    ; a name --allow-host gives
  (hk-under)     ; a name ending in .<host> of an --allow-host .<host>
  (hk-demo)      ; <RUN_ID>-<port>.<a name of the four above that the server accepts>
  (hk-other)))
(declare-const hk HostKind)
(declare-const origin-bad Bool)   ; an Origin other than http(s)://<its Host>
(declare-datatype Path ((p-page) (p-server) (p-other)))   ; a GET or HEAD of /, /chat, /panel, /page or of a file of theirs; under /plugins/<name>/; the rest
(declare-const path Path)
(declare-const self-demo Bool)    ; the server is itself, as a session's demo, the run and port the Host names (WEB-25)
(declare-const port-free Bool)    ; one of the 32 ports published for the demos is free (WEB-331)
(declare-const published Bool)    ; a live session publishes the demo's run and port
(declare-const left-over Bool)    ; none does, but the run was resumed after a crash and its demo of before is still listed (WEB-249)
(declare-const demo-under Bool)   ; the name after <RUN_ID>-<port>. is one that --allow-host .<host> alone allows (WEB-122)
; What the server finds for a request for a run's page server of a plugin (an editor's): that answers; the project's view has
; not declared it within 20 s; no run named, the plugin not enabled, or its server exits before it
; listens. That the run has no running session is `session-runs`' to say.
(declare-datatype Vsc ((v-ok) (v-late) (v-bad)))
(declare-const vsc Vsc)

; A run of install.sh with --sign-in or a flag that goes with it, the web driver not skipped.
(declare-const host-given Bool)   ; --sign-in HOST
(declare-const flag-alone Bool)   ; one of --sign-in-port, --sign-in-domain, --sign-in-flag, --tls-cert, --tls-key without --sign-in
(declare-const tls Bool)          ; both --tls-cert FILE and --tls-key FILE
(declare-const tls-half Bool)     ; only one of --tls-cert and --tls-key
(declare-const override Bool)     ; a --sign-in-flag, or an OAUTH2_PROXY_* variable, that SEC-77 does not allow
(declare-const secrets-ok Bool)   ; the three variables of WEB-16 are set, and the files of --tls-cert and --tls-key can be read
(declare-const oport-given Bool)  ; --sign-in-port
(declare-const extra-args Bool)   ; some --sign-in-flag, all of them of those SEC-77 allows

; The dashboard's sign-in check.
(declare-const dialog-open Bool)  ; one of its sign-in dialogs is open
(declare-datatype Res ((r-in) (r-out) (r-unknown)))   ; the agent's own answer: signed in, not, none
(declare-const res Res)
(declare-const declined Bool)     ; the user answered Not now in this browser since a check last found the agent signed in
; A sign-in on the dashboard that succeeded, its agent's after-sign-in hooks run (AGT-78).
(declare-const hook-fails Bool)   ; an after-sign-in hook failed (AGT-81)

; The page server.
(declare-const session-runs Bool) ; the session runs (a click); a session of the run runs (a request, a server's start)
(declare-const booting Bool)      ; it runs, and its agent is not ready yet: its run still boots
(declare-const vsc-error Bool)    ; the run's page server answers the page's first request with an error
(declare-const tab-open Bool)     ; the page opened a tab of its for the run
(declare-const server-up Bool)    ; the web UI server runs as the run's last session is deleted
(declare-const stale Bool)        ; the image it runs in is not up to date

; A request to the development server.
(declare-const proxied Bool)      ; for /api or /plugins
(declare-const dev-origin-bad Bool) ; an Origin other than the development server's own

(define-fun builds () Bool (or (= ev e-image) (= ev e-build)))   ; WEB-10's two
(assert (= (= ev e-oauth) (or host-given flag-alone)))
(assert (not (and host-given flag-alone)))
(define-fun serve () Bool (= ev e-serve))
(define-fun request () Bool (= ev e-request))
(define-fun oauth () Bool (= ev e-oauth))
(define-fun check () Bool (= ev e-check))
(define-fun dev () Bool (= ev e-dev))
(define-fun vsc-start () Bool (= ev e-vsc-start))

(assert (=> booting session-runs))
(assert (=> (= ev e-click) (and session-runs (not booting))))   ; no button to click of an ended session (WEB-328), nor of one that boots (WEB-334)
(assert (=> vsc-start session-runs))        ; WEB-110's trigger; SBX-16 refuses its container otherwise
(assert (=> (= vsc v-ok) session-runs))     ; its container went with the session (SBX-14)

; serve.sh stops before the server runs (WEB-08: "first"); the server's own checks then.
(define-fun sh-stops () Bool (or (and uv sync-fails) (and (not uv) (not venv))))
(define-fun server-runs () Bool (and serve (not sh-stops)))
(define-fun bind-refused () Bool (and off-lo (not insecure)))
(define-fun serving () Bool (and server-runs (not bind-refused)))

(assert (=> off-lo bind-other))      ; 127.0.0.1, ::1 and localhost are loopback
(assert (=> bind-other bind-given))
(assert (=> (not uv) (not sync-fails)))
(assert (=> (= hk hk-listed) allow-given))
(assert (=> (= hk hk-under) allow-dot))
(assert (=> allow-dot allow-given))
; A request meets a server that started: serve.sh and the server's checks passed.
(assert (=> request (and (not sh-stops) (not bind-refused))))
; Behind the sign-in: the stack's, without --bind, its HOST accepted as --allow-host's NAME (WEB-337).
(assert (=> subdomains stack))
(assert (=> (not path-ok) (= path p-other)))   ; a page's path, a demo's or a page server's is valid
(assert (=> stack (not self-demo)))   ; a web UI server that is itself a session's demo is one started from a checkout (WEB-25)
(assert (=> subdomains (and (not off-lo) (not bind-given) allow-given)))
(assert (not (and tls tls-half)))

(define-fun accepted () Bool
  (or (= hk hk-local) (and (= hk hk-machine) bind-other) (= hk hk-listed) (= hk hk-under) (and (= hk hk-demo) self-demo)))
(assert (not (and left-over published)))
(assert (=> demo-under (and (= hk hk-demo) allow-dot (not self-demo) (not subdomains))))   ; WEB-25 and the sign-in know whole names alone
; What the web server hands out itself, and what the web UI server gets (WEB-340, WEB-343).
(define-fun at-web () Bool (and request stack (= path p-page) (not (= hk hk-demo))))
(define-fun asked () Bool (and request (not at-web) (or (not stack) (and driver-up path-ok))))
(define-fun relayed () Bool   ; WEB-20, WEB-22, WEB-330, WEB-249: before the guard; a listed demo under WEB-122's names is the guard's to refuse
  (and asked (= hk hk-demo) (not self-demo) (not (and demo-under (or published left-over)))))
(define-fun passes () Bool (and asked (not relayed) accepted (not origin-bad)))

(define-fun oauth-runs () Bool (and oauth host-given (not tls-half) (not override) secrets-ok))
(define-fun behind () Bool (or oauth-runs (and request subdomains)))

(define-fun checked () Bool (and check (not dialog-open)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome pages (built none) false)                                   ; web/dist produced, or none (WEB-291)
(outcome build-exit (b1) false)                                      ; the build's exit status where it stops
(outcome start (stops) false)                                        ; serve.sh or the server stops at its start
(outcome serve-exit (s1 s2) (and serve (not serving)))               ; its exit status then
(outcome sync (synced) false)                                        ; the uv environment synced
(outcome bind-check (passes refuses) (and server-runs off-lo))       ; a --bind off loopback
(outcome listen-port (p8787 given) serving)
(outcome listen-host (loopback given) serving)
(outcome login (none) false)                                         ; the server's own login
(outcome page-from (web-server web-ui-server) (or at-web (and passes (= path p-page) built)))   ; who hands out a page
(outcome web-server (passes-on r502 r400) (and request stack (not at-web)))  ; what the web server does with a request that is not for a page
(outcome host-name (accepted refused) (and asked (not relayed)))   ; the request's Host
(outcome answer (r403 r502 r503 its-server) (and asked (not relayed) (= path p-server))) ; the web UI server's answer
(outcome demo (relayed r502) relayed)                                ; a demo subdomain's request
(outcome demo-signin (same) false)                                  ; the demo's sign-in: the web UI's
(outcome run-cookies (signin-removed) false)                         ; the sign-in's cookies, for a demo and a plugin's page server
(outcome demo-host-header (unchanged) false)
(outcome demo-published (none) false)                                ; which ports of the demos are published on the host
(outcome demo-own (never) false)                                     ; the server's own page or API at a demo's name
(outcome run-net (refused) (= ev e-run-net))                         ; a connection to the web UI's container that is not the web server's
(outcome web-net (refused) (= ev e-web-net))                         ; one to the web server's container, behind the sign-in, that is not the sign-in's
(outcome demo-port (opened none) false)                              ; a port of the server's own for a demo
(outcome signin-cookie (domain-wide) false)                          ; the sign-in proxy's cookie
(outcome accounts (domain-only) false)                               ; who gets through the sign-in
(outcome sign-in (runs none) oauth)                                  ; the sign-in's container after the run of install.sh
(outcome oauth-exit (s1) (and oauth (not oauth-runs)))               ; install.sh's exit status when it stops
(outcome proxy-port (p4180 given) oauth-runs)                        ; the sign-in's port
(outcome proxy-scheme (https-only) (and oauth-runs tls))             ; what the sign-in serves at its port
(outcome passed-on (passed) false)                                   ; --sign-in-flag, for oauth2-proxy
(outcome upstream-timeout (t200s) false)                             ; how long the sign-in waits for an answer
(outcome sign-check (runs) false)                                    ; whether the agent is signed in is asked
(outcome ask (asks silent) (and checked (not (= res r-in))))         ; the dashboard asks to sign in
(outcome declined-after (cleared) false)                             ; a Not now forgotten
(outcome signed-in (kept) (and (= ev e-signed-in) hook-fails))       ; the sign-in, after a hook failed
(outcome hook-warning (shown) (and (= ev e-signed-in) hook-fails))   ; the dashboard's warning of the failed hook
(outcome tab (shows-it closed) (or (= ev e-click) (and (= ev e-leave) tab-open))) ; the tab of the run's page server
(outcome tab-per-run (one) false)
(outcome vsc-button (none) false)                                    ; its button among the session's buttons
(outcome cleanup (removed) (and (= ev e-delete) server-up))          ; the run's page server and its data directory (its container went with the session, SBX-14)
(outcome image (built) false)                                        ; the image it runs in
(outcome vsc-server (started) vsc-start)                             ; code serve-web, licence accepted
(outcome vsc-runs-in (container) false)
(outcome vsc-user (user) false)
(outcome vsc-caps (none) false)
(outcome vsc-net (own-closed) false)
(outcome vsc-host (unreachable) false)                               ; the host, for a process in its container
(outcome vsc-mounts (run-only) false)
(outcome vsc-checkout-code (in-container) false)                     ; tasks, debug configs, .git/config, terminal
(outcome vsc-trust (restricted) false)
(outcome vsc-ai (off) false)
(outcome vsc-port (secret-only) false)
(outcome dev (passes-on refuses) (and dev proxied))                  ; the development server's request
(outcome dev-reload (hot) false)
(outcome dev-listen (loopback) false)
(outcome dev-login (none) false)

; --- REQUIREMENTS.md: Web UI › Installation and launch --------------------------------------------------

(clause WEB-02@612913c79ea8 (and serve (not port-given)) (listen-port p8787))
(clause WEB-03@49f96500300b (and serve port-given) (listen-port given))
(clause WEB-255@766798bce966 (and serve bind-given (not bind-refused)) (listen-host given))
(not-modelled WEB-336@bf2504a47768 "where the flags of a server in its container come from and where the stack publishes the web server: the model takes its --bind and --port as given")
(clause WEB-05@8718c100a9ed (and asked (= hk hk-listed)) (host-name accepted))
(clause WEB-242@7d90f27aef67 (and asked (or (= hk hk-local) (and (= hk hk-machine) bind-other))) (host-name accepted))
(not-modelled WEB-06@766ff07e403a "which files are projects, a standalone fact: no outcome of the model")
(not-modelled WEB-07@7fb8fb36a83d "what the host needs, a standalone fact: no outcome of the model")
(clause WEB-08@a515e3f69e57 (and serve uv (not sync-fails)) (sync synced))
(clause WEB-08@a515e3f69e57 (and serve uv sync-fails) (start stops) (serve-exit s1))
(clause WEB-245@b1c8675b8e26 (and serve (not uv) (not venv)) (start stops) (serve-exit s1))
(clause WEB-09@b6fe62a535a5 (and passes (not stack) (= path p-page) (not built)) (answer r503))
(clause WEB-10@f3817918a299 (and builds deps-ok) (pages built))
(clause WEB-340@55663881c13f at-web (page-from web-server))
(clause WEB-340@55663881c13f (and request stack (not at-web) driver-up path-ok) (web-server passes-on))
(clause WEB-340@55663881c13f (and request stack (not path-ok)) (web-server r400))
(not-modelled WEB-341@4124841eec44 "how a request, its answer and a WebSocket are passed on, unchanged and unhurried: a standalone fact, cannot conflict")
(clause WEB-342@aac81d2fb68d (and request stack (not at-web) (not driver-up) path-ok) (web-server r502))
(clause WEB-343@515c0206fc69 (and passes (not stack) (= path p-page) built) (page-from web-ui-server))
(not-modelled WEB-289@b456657df3b7 "what the build installs and bundles: a standalone fact, cannot conflict")
(not-modelled WEB-290@8f35e1d90e49 "what the core's package files name: a standalone fact, cannot conflict")
(clause WEB-291@7e1d833487c9 (and builds (not deps-ok)) (pages none) (build-exit b1))
(not-modelled WEB-11@d763930d3e7d "which page the browser shows for an address, decided in the page: no outcome of the server")

; --- REQUIREMENTS.md: Web UI › Google sign-in ------------------------------------------------------------

(clause WEB-15@d95ccebee7a2 oauth-runs (sign-in runs))
(clause WEB-16@c5325ce18bb7 (and oauth-runs (not oport-given)) (proxy-port p4180))
(clause WEB-16@c5325ce18bb7 (and oauth-runs oport-given) (proxy-port given))
(clause WEB-120@6c8a1fb7b867 (and oauth-runs extra-args) (passed-on passed))
(clause WEB-300@50290cd01640 oauth-runs (upstream-timeout t200s))
(clause WEB-276@667c372dd005 (and oauth-runs tls) (proxy-scheme https-only))
(clause WEB-247@e129652c2fa3 (and oauth (or tls-half flag-alone)) (sign-in none) (oauth-exit s1))
(not-modelled WEB-337@762335e72f76 "which port the stack publishes, the installer's model's (INST-157), and that HOST is a name of WEB-05's: the model takes it as --allow-host's")
(clause WEB-338@2cd955d6f29f (and oauth host-given (not secrets-ok)) (sign-in none) (oauth-exit s1))
(clause WEB-17@1551c2e00ea4 behind (accounts domain-only))
(not-modelled WEB-18@91f5b068be56 "how the OAuth client is made in Google's Console, the operator's: no outcome of the model")
(not-modelled WEB-121@0a6b3230750d "what Google's sign-in does for an Internal consent screen: Google's behaviour, not the model's")
(not-modelled WEB-19@79872bce7e36 "how the operator serves the signed-in UI over HTTPS, a guidance: no outcome of the model")

; --- REQUIREMENTS.md: Web UI › Demo servers behind sign-in -----------------------------------------------

(clause WEB-20@541adee5e854 (and relayed subdomains published) (demo relayed) (demo-signin same))
(clause WEB-21@3751920df0fd oauth-runs (signin-cookie domain-wide))
(clause WEB-23@68a5fd44eb2a true (demo-published none))
(clause WEB-24@4dbc7065a00a (and relayed published) (demo-host-header unchanged))
(clause WEB-25@c223470b64b7 (and asked (= hk hk-demo) self-demo) (host-name accepted))
(clause WEB-122@2523f43db0c8 (and asked (= hk hk-under)) (host-name accepted))
(clause WEB-249@7959535cb3e6 (and relayed (not published)) (demo r502))
(clause WEB-330@28827acbbdac (and relayed (not subdomains) published) (demo relayed))   ; under WEB-122's names none: `relayed`, and SEC-75 refuses
(clause WEB-331@2906e36506a4 (and serving off-lo published port-free) (demo-port opened))
(clause WEB-331@2906e36506a4 (and serving off-lo published (not port-free)) (demo-port none))
(not-modelled WEB-332@9c5772d52477 "which address the page links a demo at, decided in the page: no outcome of the server")
(not-modelled WEB-26@8ea897ef5582 "where oauth2-proxy sends the user after signing in: oauth2-proxy's redirect, no outcome of the model")

; --- REQUIREMENTS.md: Web UI › Claude sign-in state ------------------------------------------------------

(clause WEB-47@cbfa92dd5c44 checked (sign-check runs))
(clause WEB-48@c66436c501bd (and checked (= res r-out) (not declined)) (ask asks))
(clause WEB-49@646d94921d0c (and checked (= res r-out) declined) (ask silent))
(clause WEB-49@646d94921d0c (and checked (= res r-in)) (declined-after cleared))
(clause WEB-250@a5b66758a051 (and checked (= res r-unknown)) (ask silent))
(clause WEB-277@c1ac89a7d6cc (and (= ev e-signed-in) hook-fails) (signed-in kept) (hook-warning shown))

; --- REQUIREMENTS.md: Web UI › VS Code -------------------------------------------------------------------

(clause WEB-108@7e3051d3b8b6 (and (= ev e-click) session-runs (not vsc-error)) (tab shows-it) (tab-per-run one))
(clause WEB-328@5b0b005a452e (not session-runs) (vsc-button none))
(clause WEB-334@a1342ddd2bf9 booting (vsc-button none))
(clause WEB-109@3bf6d3d9a9c2 vsc-start (vsc-runs-in container))
(clause WEB-110@e6a0ff25eae9 vsc-start (vsc-server started))
(clause WEB-110@e6a0ff25eae9 (and vsc-start stale) (image built))
(clause WEB-111@219cd66956ce vsc-start (vsc-user user) (vsc-caps none) (vsc-net own-closed))
(clause WEB-142@3232d2ecb2da vsc-start (vsc-mounts run-only))
(clause WEB-112@33c4e549a9da (and (= ev e-delete) server-up) (cleanup removed))
(clause WEB-113@d9586993c8a5 vsc-start (vsc-checkout-code in-container))
(clause WEB-115@131f6efa7dd0 vsc-start (vsc-ai off))
(clause WEB-116@b451b60eacbd vsc-start (vsc-port secret-only))
(clause WEB-143@c204234bd8f9 (and passes (= path p-server) (= vsc v-ok)) (answer its-server))
(clause WEB-252@a60f5df80a3d (and passes (= path p-server) (or (not session-runs) (= vsc v-bad))) (answer r502))
(clause WEB-253@0ad040a26836 (and passes (= path p-server) session-runs (= vsc v-late)) (answer r503))
(clause WEB-251@50b29cf7d317 (and (= ev e-click) vsc-error) (tab closed))
(clause WEB-254@9a62cee4096f (and (= ev e-leave) tab-open) (tab closed))

; --- REQUIREMENTS.md: Web UI › Development server --------------------------------------------------------

(clause WEB-118@fb3be3ccac33 (and dev proxied (not dev-origin-bad)) (dev passes-on))
(clause WEB-118@fb3be3ccac33 (and dev (not proxied)) (dev-reload hot))

; --- SECURITY.md: Web UI › Installation and launch -------------------------------------------------------

(not-modelled SEC-85@760f99343554 "where the pages load plugin dependencies from: a standalone fact, cannot conflict")

; --- SECURITY.md: Web UI › Network exposure --------------------------------------------------------------

(clause WEB-12@6924e300ed02 serve (login none))
(clause WEB-144@d950331eadfe (and serve (not bind-given)) (listen-host loopback))
(clause WEB-13@73b67126d361 (and server-runs bind-refused) (bind-check refuses) (start stops) (serve-exit s2))
(clause WEB-14@6bb06da9a8f6 (and server-runs off-lo insecure) (bind-check passes))
(clause SEC-127@c9498a06fe35 (= ev e-run-net) (run-net refused))
(clause SEC-133@c4574f03cf18 (= ev e-web-net) (web-net refused))
(not-modelled SEC-130@3e3eed7b816c "what the documentation says of the published ports: a standalone fact, cannot conflict")
(clause SEC-75@36f14eb8df0c (and asked (not relayed) (not accepted)) (host-name refused) (answer r403))
(clause SEC-75@36f14eb8df0c (and asked (not relayed) origin-bad) (answer r403))

; --- SECURITY.md: Web UI › Google sign-in ----------------------------------------------------------------

(clause SEC-77@3be37dcc22ad (and oauth host-given override) (sign-in none) (oauth-exit s1))

; --- SECURITY.md: Web UI › Demo servers behind sign-in ---------------------------------------------------

(clause SEC-112@159f7d4a1a6d (and relayed (not published)) (demo-own never))
(clause WEB-22@93729ac1ff79 (and relayed subdomains published) (demo relayed) (run-cookies signin-removed))
(clause WEB-22@93729ac1ff79 (and passes subdomains (= path p-server) (= vsc v-ok)) (run-cookies signin-removed))

; --- SECURITY.md: Web UI › VS Code -----------------------------------------------------------------------

(clause WEB-114@fa4e103442ec vsc-start (vsc-trust restricted))
(clause SEC-131@860391321b2b vsc-start (vsc-host unreachable))

; --- SECURITY.md: Web UI › Development server ------------------------------------------------------------

(clause WEB-119@cdc72f5777d0 dev (dev-listen loopback))
(clause WEB-145@4f59fe939112 dev (dev-login none))
(clause SEC-76@81e53d9edf83 (and dev proxied dev-origin-bad) (dev refuses))
