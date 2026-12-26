; The web UI's access and served tools' model (SPEC-39): how the web UI's server is installed and
; started, who may reach it and what it answers, the Google sign-in in front of it with the sessions'
; demo servers behind it, the dashboard's Claude sign-in check, a run's VS Code, and the development
; server, as clauses "condition over situation variables → outcome values". FORMAL_MODEL.md says how
; it is read.
;
; A situation is one event (`ev`) and what it meets: the install hook's run, a build in web/, a start
; of serve.sh, one request to the running server, a start of serve-oauth.py or the end of one of its
; two children, one sign-in check of the dashboard, a sign-in on the dashboard that succeeded, a
; click on the VS Code button, a session's page going away, a run's last session deleted, a run's VS Code server started, and one request to the
; development server. The server's own start (its flags and checks) stays in the situation of a
; request, as the start that succeeded. Where a server "listens" on what, the model decides only for a
; start that went on (WEB-02, WEB-03, WEB-144, WEB-255 against the stops of WEB-08, WEB-245, WEB-13,
; WEB-235), as different outcomes, so a stop never meets them.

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

(declare-datatype Ev ((e-install) (e-build) (e-serve) (e-request) (e-oauth) (e-oauth-end) (e-check) (e-signed-in)
                      (e-click) (e-leave) (e-delete) (e-vsc-start) (e-dev)))
(declare-const ev Ev)

; The web driver's install hook (WEB-212, WEB-243, WEB-244, SEC-78).
(declare-const node-ok Bool)      ; Node 20.19 or later with npm is there when the hook starts
(declare-const consent Bool)      ; install.sh was given --yes, or the user agrees when asked
(declare-const sum-ok Bool)       ; the downloaded tarball matches its SHA-256 in SHASUMS256.txt

; A start of serve.sh and the server's own checks; for a request, the start that succeeded.
(declare-const uv Bool)           ; uv is installed
(declare-const venv Bool)         ; the checkout has its uv environment
(declare-const sync-fails Bool)   ; uv sync fails
(declare-const port-given Bool)   ; --port N
(declare-const bind-given Bool)   ; --bind HOST
(declare-const off-lo Bool)       ; HOST is not loopback (or a name that resolves to no address)
(declare-const bind-other Bool)   ; HOST is none of 127.0.0.1, ::1 and localhost (WEB-242: ::1 counts as loopback)
(declare-const insecure Bool)     ; --insecure-no-login
(declare-const projects-given Bool) ; --projects DIR
(declare-const projects-other Bool) ; DIR resolves to another directory than the environment file's
(declare-const allow-given Bool)  ; some --allow-host NAME
(declare-const allow-dot Bool)    ; some --allow-host .<host>
(declare-const built Bool)        ; web/dist holds the built pages
(declare-const deps-ok Bool)      ; every plugin web part's own dependencies install as its lock file pins them (WEB-289, WEB-291)
(declare-const subdomains Bool)   ; the server is serve-oauth.py's (SANDBOX_WEB_SUBDOMAINS=1)

; One request to the running server: its Host (without its port), Origin and path.
(declare-datatype HostKind (
  (hk-local)     ; 127.0.0.1, localhost or [::1]
  (hk-machine)   ; the host name, <host name>.local, the --bind name or address, an IPv4 address of 0.0.0.0's
  (hk-listed)    ; a name --allow-host gives
  (hk-under)     ; a name ending in .<host> of an --allow-host .<host>
  (hk-demo)      ; <RUN_ID>-<port>.<a name of the four above that the server accepts>
  (hk-other)))
(declare-const hk HostKind)
(declare-const origin-bad Bool)   ; an Origin other than http(s)://<its Host>
(declare-datatype Path ((p-page) (p-vscode) (p-other)))   ; /, /chat, /panel, /page; under /plugins/vs-code/; the rest
(declare-const path Path)
(declare-const self-demo Bool)    ; the server is itself, as a session's demo, the run and port the Host names (WEB-25)
(declare-const port-free Bool)    ; the server can open a port of its own for a demo (WEB-331)
(declare-const published Bool)    ; a live session publishes the demo's run and port
(declare-const left-over Bool)    ; none does yet, but the run was resumed after a crash and its demo of before is still listed (WEB-249's window)
(declare-const demo-under Bool)   ; the name after <RUN_ID>-<port>. is one that --allow-host .<host> alone allows (WEB-122)
; What the server finds for a request for a run's VS Code: its server answers; the project's view has
; not declared it within 20 s; no run named, the plugin not enabled, or its server exits before it
; listens. That the run has no running session is `session-runs`' to say.
(declare-datatype Vsc ((v-ok) (v-late) (v-bad)))
(declare-const vsc Vsc)

; A start of serve-oauth.py, and the end of one of its children.
(declare-const host-given Bool)   ; --host NAME
(declare-const bad-arg Bool)      ; an argument before -- that is none of --host, --port, --domain, --tls-cert, --tls-key with its value
(declare-const tls Bool)          ; both --tls-cert FILE and --tls-key FILE
(declare-const tls-half Bool)     ; only one of --tls-cert and --tls-key
(declare-const override Bool)     ; an argument after --, or an OAUTH2_PROXY_* variable, that SEC-77 does not allow
(declare-const proxy-installed Bool) ; oauth2-proxy is installed
(declare-const secrets-set Bool)  ; the three variables of WEB-16 are set
(declare-const oport-given Bool)  ; serve-oauth.py's --port
(declare-const upstream-env Bool) ; SANDBOX_WEB_UPSTREAM_PORT is set
(declare-const extra-args Bool)   ; arguments after --, all of them of those SEC-77 allows
(declare-const by-signal Bool)    ; the child that ended was ended by a signal

; The dashboard's sign-in check.
(declare-const dialog-open Bool)  ; one of its sign-in dialogs is open
(declare-datatype Res ((r-in) (r-out) (r-unknown)))   ; claude auth status: 0, another status, no answer
(declare-const res Res)
(declare-const declined Bool)     ; the user answered Not now in this browser since a check last found Claude signed in
; A sign-in on the dashboard that succeeded, its agent's after-sign-in hooks run (AGT-78).
(declare-const hook-fails Bool)   ; an after-sign-in hook failed (AGT-81)

; VS Code.
(declare-const session-runs Bool) ; the session runs (a click); a session of the run runs (a request, a server's start)
(declare-const booting Bool)      ; it runs, and its agent is not ready yet: its run still boots
(declare-const vsc-error Bool)    ; the run's VS Code server answers the page's first request with an error
(declare-const tab-open Bool)     ; the page opened a VS Code tab for the run
(declare-const server-up Bool)    ; the web UI server runs as the run's last session is deleted
(declare-const stale Bool)        ; the claude-sandbox-vscode image is not up to date

; A request to the development server.
(declare-const proxied Bool)      ; for /api or /plugins
(declare-const dev-origin-bad Bool) ; an Origin other than the development server's own

(define-fun install () Bool (= ev e-install))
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

(define-fun avail () Bool (or node-ok (and consent sum-ok)))   ; Node there, or installed by WEB-243

; serve.sh stops before the server runs (WEB-08: "first"); the server's own checks then.
(define-fun sh-stops () Bool (or (and uv sync-fails) (and (not uv) (not venv))))
(define-fun server-runs () Bool (and serve (not sh-stops)))
(define-fun bind-refused () Bool (and off-lo (not insecure)))
(define-fun serving () Bool (and server-runs (not bind-refused) (not projects-other)))

(assert (=> off-lo bind-other))      ; 127.0.0.1, ::1 and localhost are loopback
(assert (=> bind-other bind-given))
(assert (=> projects-other projects-given))
(assert (=> (not uv) (not sync-fails)))
(assert (=> (= ev e-build) node-ok))   ; a build by hand, with the Node WEB-10 names
(assert (=> (= hk hk-listed) allow-given))
(assert (=> (= hk hk-under) allow-dot))
(assert (=> allow-dot allow-given))
; A request meets a server that started: serve.sh and the server's checks passed.
(assert (=> request (and (not sh-stops) (not bind-refused) (not projects-other))))
; serve-oauth.py's server: on 127.0.0.1, with --allow-host NAME.
(assert (=> subdomains (and (not off-lo) (not bind-given) allow-given)))
(assert (not (and tls tls-half)))

(define-fun accepted () Bool
  (or (= hk hk-local) (and (= hk hk-machine) bind-other) (= hk hk-listed) (= hk hk-under) (and (= hk hk-demo) self-demo)))
(assert (not (and left-over published)))
(assert (=> demo-under (and (= hk hk-demo) allow-dot (not self-demo) (not subdomains))))   ; WEB-25 and serve-oauth.py know whole names alone
(define-fun relayed () Bool   ; WEB-20, WEB-22, WEB-330, WEB-249: before the guard; a listed demo under WEB-122's names is the guard's to refuse
  (and request (= hk hk-demo) (not self-demo) (not (and demo-under (or published left-over)))))
(define-fun passes () Bool (and request (not relayed) accepted (not origin-bad)))

(define-fun stop247 () Bool (or (not host-given) bad-arg tls-half))
(define-fun stop248 () Bool (and (not proxy-installed) (not stop247) (not override)))
(define-fun stop256 () Bool (and (not secrets-set) (not stop247) (not override) proxy-installed))
(define-fun oauth-runs () Bool (and oauth (not stop247) (not override) proxy-installed secrets-set))
(define-fun behind () Bool (or oauth-runs (and request subdomains)))

(define-fun checked () Bool (and check (not dialog-open)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome hook (builds stops) install)                                ; the install hook's run
(outcome node (installed untouched) (and install (not node-ok) consent)) ; ~/.local/node
(outcome pages (built none) false)                                   ; web/dist produced, or none (WEB-291)
(outcome build-exit (b1) false)                                      ; the build's exit status where it stops
(outcome start (stops) false)                                        ; serve.sh or the server stops at its start
(outcome serve-exit (s1 s2) (and serve (not serving)))               ; its exit status then
(outcome sync (synced) false)                                        ; the uv environment synced
(outcome bind-check (passes refuses) (and server-runs off-lo))       ; a --bind off loopback
(outcome projects-from (dir) false)                                  ; the projects read from --projects DIR
(outcome listen-port (p8787 given) serving)
(outcome listen-host (loopback given) serving)
(outcome login (none) false)                                         ; the server's own login
(outcome host-name (accepted refused) (and request (not relayed)))   ; the request's Host
(outcome answer (r403 r502 r503 vscode) (and request (not relayed) (= path p-vscode))) ; the server's answer
(outcome demo (relayed old-address r502) relayed)                                ; a demo subdomain's request
(outcome demo-signin (same) false)                                  ; the demo's sign-in: the web UI's
(outcome demo-cookies (signin-removed) false)                        ; the sign-in's cookies, for the demo
(outcome demo-host-header (unchanged) false)
(outcome demo-published (none) false)                                ; which ports of the demos are published on the host
(outcome demo-own (never) false)                                     ; the server's own page or API at a demo's name
(outcome demo-port (opened none) false)                              ; a port of the server's own for a demo
(outcome signin-cookie (domain-wide) false)                          ; the sign-in proxy's cookie
(outcome accounts (domain-only) false)                               ; who gets through the sign-in
(outcome oauth-servers (started none) oauth)                         ; what serve-oauth.py starts
(outcome oauth-exit (s1 s2) (and oauth (not oauth-runs)))            ; its exit status when it stops
(outcome proxy-port (p4180 given) oauth-runs)                        ; oauth2-proxy's port
(outcome proxy-scheme (https-only) (and oauth-runs tls))             ; what oauth2-proxy serves at its port
(outcome upstream-port (p8786 env) oauth-runs)                       ; the web UI server's port behind it
(outcome passed-on (passed) false)                                   ; arguments after -- for oauth2-proxy
(outcome upstream-timeout (t200s) false)                             ; oauth2-proxy's --upstream-timeout
(outcome oauth-end (other-stopped) (= ev e-oauth-end))               ; one child ended: the other
(outcome oauth-end-exit (childs signal128) (= ev e-oauth-end))       ; serve-oauth.py's status then
(outcome sign-check (runs) false)                                    ; claude auth status asked
(outcome ask (asks silent) (and checked (not (= res r-in))))         ; the dashboard asks to sign in
(outcome declined-after (cleared) false)                             ; a Not now forgotten
(outcome signed-in (kept) (and (= ev e-signed-in) hook-fails))       ; the sign-in, after a hook failed
(outcome hook-warning (shown) (and (= ev e-signed-in) hook-fails))   ; the dashboard's warning of the failed hook
(outcome tab (shows-vscode closed) (or (= ev e-click) (and (= ev e-leave) tab-open))) ; the run's VS Code tab
(outcome tab-per-run (one) false)
(outcome vsc-button (none) false)                                    ; the VS Code button among the session's buttons
(outcome cleanup (removed) (and (= ev e-delete) server-up))          ; the run's VS Code server and data directory (its container went with the session, SBX-14)
(outcome image (built) false)                                        ; claude-sandbox-vscode
(outcome vsc-server (started) vsc-start)                             ; code serve-web, licence accepted
(outcome vsc-runs-in (container) false)
(outcome vsc-user (user) false)
(outcome vsc-caps (none) false)
(outcome vsc-net (own-closed) false)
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

(not-modelled WEB-209@e50e29831f09 "a declaration in the driver's manifest, a standalone fact: the installer's model takes it up")
(not-modelled WEB-210@bfc59565eea3 "a declaration in the driver's manifest, a standalone fact: the installer's model takes it up")
(clause WEB-212@2859fcf2f33c (and install avail) (hook builds))
(clause WEB-243@0179c50b28b9 (and install (not node-ok) consent sum-ok) (node installed))
(clause WEB-244@3eff8ea31421 (and install (not node-ok) (not consent)) (hook stops))
(clause WEB-02@02154b509e53 (and serve (not port-given)) (listen-port p8787))
(clause WEB-03@49f96500300b (and serve port-given) (listen-port given))
(clause WEB-255@766798bce966 (and serve bind-given (not bind-refused)) (listen-host given))
(clause WEB-04@3788be3d3a57 (and serving projects-given) (projects-from dir))
(clause WEB-235@032a629a2c21 (and server-runs projects-other) (start stops) (serve-exit s2))
(clause WEB-05@8718c100a9ed (and request (= hk hk-listed)) (host-name accepted))
(clause WEB-242@e21cde0380ec (and request (or (= hk hk-local) (and (= hk hk-machine) bind-other))) (host-name accepted))
(not-modelled WEB-06@61eaba9f1c1e "which files are projects, a standalone fact: no outcome of the model")
(not-modelled WEB-07@1db765855e12 "what the host needs, a standalone fact: no outcome of the model")
(clause WEB-08@a515e3f69e57 (and serve uv (not sync-fails)) (sync synced))
(clause WEB-08@a515e3f69e57 (and serve uv sync-fails) (start stops) (serve-exit s1))
(clause WEB-245@b1c8675b8e26 (and serve (not uv) (not venv)) (start stops) (serve-exit s1))
(clause WEB-09@febea51f96de (and passes (= path p-page) (not built)) (answer r503))
(clause WEB-10@f64296ab4078 (and (or (and install avail) (= ev e-build)) deps-ok) (pages built))
(not-modelled WEB-289@b456657df3b7 "what the build installs and bundles: a standalone fact, cannot conflict")
(not-modelled WEB-290@8f35e1d90e49 "what the core's package files name: a standalone fact, cannot conflict")
(clause WEB-291@7e1d833487c9 (and (or (and install avail) (= ev e-build)) (not deps-ok)) (pages none) (build-exit b1))
(not-modelled WEB-11@d763930d3e7d "which page the browser shows for an address, decided in the page: no outcome of the server")

; --- REQUIREMENTS.md: Web UI › Google sign-in ------------------------------------------------------------

(clause WEB-15@4d415c6e6fcc oauth-runs (oauth-servers started))
(clause WEB-15@4d415c6e6fcc (and oauth-runs (not upstream-env)) (upstream-port p8786))
(clause WEB-15@4d415c6e6fcc (and oauth-runs upstream-env) (upstream-port env))
(clause WEB-16@eb9cee243383 (and oauth-runs (not oport-given)) (proxy-port p4180))
(clause WEB-16@eb9cee243383 (and oauth-runs oport-given) (proxy-port given))
(clause WEB-120@97a83b5a68e4 (and oauth-runs extra-args) (passed-on passed))
(clause WEB-300@88fcaf54852d oauth-runs (upstream-timeout t200s))
(clause WEB-276@6c3741bc898a (and oauth-runs tls) (proxy-scheme https-only))
(clause WEB-247@843fc3e1ce0a (and oauth stop247) (oauth-servers none) (oauth-exit s2))
(clause WEB-248@9bffdffc6c9c (and oauth stop248) (oauth-servers none) (oauth-exit s1))
(clause WEB-256@7bd798bd0187 (and oauth stop256) (oauth-servers none) (oauth-exit s2))
(clause WEB-246@127b0b083d24 (and (= ev e-oauth-end) (not by-signal)) (oauth-end other-stopped) (oauth-end-exit childs))
(clause WEB-246@127b0b083d24 (and (= ev e-oauth-end) by-signal) (oauth-end other-stopped) (oauth-end-exit signal128))
(clause WEB-17@be1cb6bce6fc behind (accounts domain-only))
(not-modelled WEB-18@91f5b068be56 "how the OAuth client is made in Google's Console, the operator's: no outcome of the model")
(not-modelled WEB-121@0a6b3230750d "what Google's sign-in does for an Internal consent screen: Google's behaviour, not the model's")
(not-modelled WEB-19@3547e7faf27b "how the operator serves the signed-in UI over HTTPS, a guidance: no outcome of the model")

; --- REQUIREMENTS.md: Web UI › Demo servers behind sign-in -----------------------------------------------

(clause WEB-20@85f99e6bce3f (and relayed subdomains published) (demo relayed) (demo-signin same))
(clause WEB-21@3751920df0fd oauth-runs (signin-cookie domain-wide))
(clause WEB-23@68a5fd44eb2a true (demo-published none))
(clause WEB-24@4dbc7065a00a (and relayed published) (demo-host-header unchanged))
(clause WEB-25@c223470b64b7 (and request (= hk hk-demo) self-demo) (host-name accepted))
(clause WEB-122@2523f43db0c8 (and request (= hk hk-under)) (host-name accepted))
(clause WEB-249@1f9fbec1c689 (and relayed (not published) (not left-over)) (demo r502))
(clause WEB-249@1f9fbec1c689 (and relayed left-over) (demo old-address))
(clause WEB-330@8d9ae3b1cfea (and relayed (not subdomains) published) (demo relayed))   ; under WEB-122's names none: `relayed`, and SEC-75 refuses
(clause WEB-331@a89a14df275b (and serving off-lo published port-free) (demo-port opened))
(clause WEB-331@a89a14df275b (and serving off-lo published (not port-free)) (demo-port none))
(not-modelled WEB-332@8d4784b2dbfd "which address the page links a demo at, decided in the page: no outcome of the server")
(not-modelled WEB-26@8ea897ef5582 "where oauth2-proxy sends the user after signing in: oauth2-proxy's redirect, no outcome of the model")

; --- REQUIREMENTS.md: Web UI › Claude sign-in state ------------------------------------------------------

(clause WEB-47@6b681f8af629 checked (sign-check runs))
(clause WEB-48@108ae0c0771f (and checked (= res r-out) (not declined)) (ask asks))
(clause WEB-49@60781185f714 (and checked (= res r-out) declined) (ask silent))
(clause WEB-49@60781185f714 (and checked (= res r-in)) (declined-after cleared))
(clause WEB-250@1b846d00e4db (and checked (= res r-unknown)) (ask silent))
(clause WEB-277@c1ac89a7d6cc (and (= ev e-signed-in) hook-fails) (signed-in kept) (hook-warning shown))

; --- REQUIREMENTS.md: Web UI › VS Code -------------------------------------------------------------------

(clause WEB-108@7e3051d3b8b6 (and (= ev e-click) session-runs (not vsc-error)) (tab shows-vscode) (tab-per-run one))
(clause WEB-328@5b0b005a452e (not session-runs) (vsc-button none))
(clause WEB-334@02aac5a12ced booting (vsc-button none))
(clause WEB-109@3bf6d3d9a9c2 vsc-start (vsc-runs-in container))
(clause WEB-110@e6a0ff25eae9 vsc-start (vsc-server started))
(clause WEB-110@e6a0ff25eae9 (and vsc-start stale) (image built))
(clause WEB-111@14a0a2e20fbe vsc-start (vsc-user user) (vsc-caps none) (vsc-net own-closed))
(clause WEB-142@3232d2ecb2da vsc-start (vsc-mounts run-only))
(clause WEB-112@33c4e549a9da (and (= ev e-delete) server-up) (cleanup removed))
(clause WEB-113@d9586993c8a5 vsc-start (vsc-checkout-code in-container))
(clause WEB-115@131f6efa7dd0 vsc-start (vsc-ai off))
(clause WEB-116@b451b60eacbd vsc-start (vsc-port secret-only))
(clause WEB-143@c204234bd8f9 (and passes (= path p-vscode) (= vsc v-ok)) (answer vscode))
(clause WEB-252@f0c634fd31fe (and passes (= path p-vscode) (or (not session-runs) (= vsc v-bad))) (answer r502))
(clause WEB-253@960364c37a2a (and passes (= path p-vscode) session-runs (= vsc v-late)) (answer r503))
(clause WEB-251@50b29cf7d317 (and (= ev e-click) vsc-error) (tab closed))
(clause WEB-254@9a62cee4096f (and (= ev e-leave) tab-open) (tab closed))
(not-modelled WEB-117@f0815da23810 "what the plugin's description says, a text: no outcome of the model")

; --- REQUIREMENTS.md: Web UI › Development server --------------------------------------------------------

(clause WEB-118@fb3be3ccac33 (and dev proxied (not dev-origin-bad)) (dev passes-on))
(clause WEB-118@fb3be3ccac33 (and dev (not proxied)) (dev-reload hot))

; --- SECURITY.md: Web UI › Installation and launch -------------------------------------------------------

(clause SEC-78@1c208c0d87b6 (and install (not node-ok) consent (not sum-ok)) (node untouched) (hook stops))
(not-modelled SEC-85@255dc06358cf "where the pages load plugin dependencies from: a standalone fact, cannot conflict")

; --- SECURITY.md: Web UI › Network exposure --------------------------------------------------------------

(clause WEB-12@6924e300ed02 serve (login none))
(clause WEB-144@65a27060edcc (and serve (not bind-given)) (listen-host loopback))
(clause WEB-13@06bafb44de68 (and server-runs bind-refused) (bind-check refuses) (start stops) (serve-exit s2))
(clause WEB-14@6bb06da9a8f6 (and server-runs off-lo insecure) (bind-check passes))
(clause SEC-75@defb79fddf2f (and request (not relayed) (not accepted)) (host-name refused) (answer r403))
(clause SEC-75@defb79fddf2f (and request (not relayed) origin-bad) (answer r403))

; --- SECURITY.md: Web UI › Google sign-in ----------------------------------------------------------------

(clause SEC-77@12a979d1677c (and oauth override) (oauth-servers none) (oauth-exit s2))

; --- SECURITY.md: Web UI › Demo servers behind sign-in ---------------------------------------------------

(clause SEC-112@e2144d414ebe (and relayed (not published)) (demo-own never))
(clause WEB-22@185d366303bd (and relayed subdomains published) (demo relayed) (demo-cookies signin-removed))

; --- SECURITY.md: Web UI › VS Code -----------------------------------------------------------------------

(clause WEB-114@fa4e103442ec vsc-start (vsc-trust restricted))

; --- SECURITY.md: Web UI › Development server ------------------------------------------------------------

(clause WEB-119@cdc72f5777d0 dev (dev-listen loopback))
(clause WEB-145@4f59fe939112 dev (dev-login none))
(clause SEC-76@81e53d9edf83 (and dev proxied dev-origin-bad) (dev refuses))
