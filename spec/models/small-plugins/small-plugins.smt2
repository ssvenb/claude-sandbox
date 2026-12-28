; The small plugins' model (SPEC-45): one run of the sandbox with the ca-certs, vpn, agent-status,
; data-mounts and virtualization plugins, each enabled or not: the checks their host stages make at the
; run's start, what the run's container then gets, and, as the run goes on, the agent's status changes,
; the VPN services' connections and the run's end. FORMAL_MODEL.md says how it is read.
;
; A situation is which of the plugins the run's configuration enables and their settings, what the host
; has (certificates added by hand, /dev/net/tun, openconnect, Sysbox, /dev/kvm), what the NetBird
; management server and the AnyConnect server answer, and what happens in the run: the agent's last hook
; event and whether its terminal can be written to, a change of a session's status the web UI sees, the
; enrolment, the AnyConnect connection and the routes it declares, the Docker daemon's start, the run's
; end. "Stop the run with an error message" is a stop at the start (`startup`): the run's container does
; not start. AC-13's stop comes later, in the container before the agent starts (`in-container-stop`).

(sections
  "REQUIREMENTS.md: Plugins › ca-certs"
  "REQUIREMENTS.md: Plugins › vpn"
  "REQUIREMENTS.md: Plugins › vpn › NetBird"
  "REQUIREMENTS.md: Plugins › vpn › AnyConnect"
  "REQUIREMENTS.md: Plugins › agent-status"
  "REQUIREMENTS.md: Plugins › data-mounts"
  "REQUIREMENTS.md: Plugins › virtualization"
  "SECURITY.md: Plugins › vpn"
  "SECURITY.md: Plugins › virtualization")

; --- the situation: ca-certs ---------------------------------------------------------------------------------

(declare-const ca Bool)              ; the run's configuration switches ca-certs on
(declare-const ca-dir-ok Bool)       ; install.sh handed over a file of the host's that openssl reads as a certificate
(declare-const ca-junk Bool)         ; … and a file openssl reads as none

; --- the situation: vpn ---------------------------------------------------------------------------------------

(declare-const vpn Bool)             ; `.plugins["vpn"].services` lists one or more services: the plugin runs
(declare-const bad-entry Bool)       ; an entry of no known `type`, or a second of one type (VPN-03)
(declare-const auth-bad Bool)        ; a service's `auth` names no authentication, or one of a type it does not take (VPN-04)
(declare-const old-section Bool)     ; the project file has a `.plugins["netbird"]` (VPN-07)
(declare-const tun Bool)             ; the host has /dev/net/tun
(declare-const nb Bool)              ; a NetBird service is listed
(declare-const ac Bool)              ; an AnyConnect service is listed
(assert (=> (or nb ac bad-entry auth-bad) vpn))

; --- the situation: the NetBird service -----------------------------------------------------------------------

(declare-datatype NbAuth ((a-pat) (a-key)))   ; the NetBird service's `auth` type: a netbird-pat or a netbird-setup-key
(declare-const nb-auth NbAuth)
(declare-const groups-ok Bool)       ; `groups` is a list of one or more group names or IDs
(declare-const expiry-ok Bool)       ; `keyExpiry` is a whole number from 60 to 86400
(declare-const server-ok Bool)       ; the management server lists its groups, has each of `groups`, creates the key
(declare-const enrol-fails Bool)     ; the container fails to enrol as a peer
(declare-const run-ends Bool)        ; the run ends, fails or is interrupted (SIGINT, SIGTERM, SIGHUP)
(declare-const delete-fails Bool)    ; one of the teardown's deletions fails

(define-fun pat () Bool (and nb (= nb-auth a-pat)))
(assert (=> (not (= nb-auth a-pat)) (and groups-ok expiry-ok server-ok)))   ; a setup key asks no server
(define-fun minted () Bool (and pat tun groups-ok expiry-ok server-ok))      ; the run's setup key is minted
(assert (=> delete-fails (and minted run-ends)))

; --- the situation: the AnyConnect service --------------------------------------------------------------------

(declare-const ac-server-ok Bool)    ; `server` is a host name (optionally with a :port) or an https:// URL
(declare-const ac-lists-ok Bool)     ; every `routes` entry is a CIDR network but a default route, every `domains` entry a domain name
(declare-const openconnect Bool)     ; the host has openconnect
(declare-datatype Login ((l-ok) (l-more) (l-failed)))   ; the host's login: done, the server asks for more, failed
(declare-const ac-login Login)
(declare-const ac-connect-fails Bool)   ; the container fails to connect on the session
(declare-const ac-split Bool)        ; the server declares a split-include network other than a default route
(declare-const ac-routes Bool)       ; the service's `routes` is not empty
(declare-const logout-fails Bool)    ; the host's logout at the run's end fails

(assert (=> (not ac) (and ac-server-ok ac-lists-ok openconnect (= ac-login l-ok) (not ac-routes))))

; --- the situation: agent-status -----------------------------------------------------------------------------

(declare-const ast Bool)             ; the run's configuration switches agent-status on
(declare-const featured Bool)          ; the run's agent has the feature that agent-status needs
(declare-datatype Hook ((h-none) (h-prompt) (h-tool) (h-question) (h-permission) (h-stop)))   ; the agent's last hook event
(declare-const hook Hook)
(declare-const terminal-ok Bool)     ; the agent's terminal can be written to
(declare-const webhook Bool)         ; `webhook` is set
(declare-const web-session Bool)     ; the run is a session the web UI runs
(declare-datatype Change ((sc-none) (sc-idle) (sc-startup-idle) (sc-question) (sc-working)))   ; a change of the session's status
(declare-const change Change)
(declare-const google Bool)          ; `webhookType` is google-chat (else generic, the default)

(define-fun ast-on () Bool (and ast featured))
(assert (=> (not ast-on) (= hook h-none)))
(assert (=> (not web-session) (= change sc-none)))

; --- the situation: what a plugin is switched on for ------------------------------------------------------------

(declare-const dm Bool)              ; the run's configuration switches data-mounts on
(declare-const read-only Bool)       ; its `readOnly` is true

(declare-const docker Bool)          ; virtualization's `docker` is on
(declare-const kvm Bool)             ; virtualization's `kvm` is on
(declare-const sysbox Bool)          ; the host's Docker answers and lists sysbox-runc
(declare-const kvm-dev Bool)         ; the host has the character device /dev/kvm
(declare-const dockerd-fails Bool)   ; the sandbox's own Docker daemon exits, or does not answer within 30 s

(assert (=> dockerd-fails docker))
(declare-const resolver-fails Bool)  ; the resolver of the containers of the sandbox's own Docker does not start (VIRT-10, VIRT-11)
(assert (=> resolver-fails docker))

; --- the run --------------------------------------------------------------------------------------------------

; Where the run stops at its start: CA-04, VPN-03, VPN-04, VPN-06, NB-06, NB-08..NB-10, AC-02, AC-06, AC-07,
; AC-12, AC-17, VIRT-03, VIRT-06.
(define-fun stops () Bool
  (or (and ca (not ca-dir-ok))
      bad-entry
      auth-bad
      (and vpn (not tun))
      (and nb (= nb-auth a-key))
      (and ac (or (not ac-server-ok) (not ac-lists-ok) (not openconnect) (not (= ac-login l-ok))))
      (and pat (or (not groups-ok) (not expiry-ok) (not server-ok)))
      (and docker (not sysbox))
      (and kvm (not kvm-dev))))
(define-fun up () Bool (not stops))   ; the run's container starts

(assert (=> enrol-fails (and nb up)))
(assert (=> ac-connect-fails (and ac up)))
(define-fun ac-connected () Bool (and ac up (not ac-connect-fails)))
(define-fun ac-full () Bool (and (not ac-split) (not ac-routes)))     ; nothing to route but a full tunnel (AC-13)
(assert (=> logout-fails (and ac up run-ends)))
(assert (=> dockerd-fails up))
(assert (=> resolver-fails up))
(assert (=> (not up) (and (= hook h-none) (= change sc-none))))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------------

(outcome startup (stops) false)                          ; the run stops with an error message at its start

(outcome certificates (installed) false)                 ; the certificates handed over, in the trust stores
(outcome ca-env (bundle) false)                          ; NODE_EXTRA_CA_CERTS, SSL_CERT_FILE, REQUESTS_CA_BUNDLE
(outcome non-certificate (skipped-warned) false)         ; a file handed over that is no certificate

(outcome enrolment (attempted) false)                    ; the container's own peer
(outcome setup-key (minted-single-use) false)            ; the key the host mints with a netbird-pat
(outcome pat-in-container (never) false)                 ; whether the PAT enters the container
(outcome pat-sent-to (api-alone) false)                  ; where the PAT goes
(outcome setup-key-in (credentials-file) false)          ; how the run's setup key reaches the container
(outcome nb-brief (peer-name unreachable) (and nb up))   ; what the agent is told of the mesh
(outcome nb-run (goes-on) false)                         ; the run after a failed enrolment
(outcome teardown (key-and-peers) false)                 ; what the host deletes at the run's end
(outcome teardown-failure (warn-go-on) false)            ; what a failed deletion does

(outcome services (each-on-its-own) false)               ; how the plugin connects its services
(outcome tun-device (added) false)                       ; NET_ADMIN and /dev/net/tun in the container
(outcome old-section-read (never) false)                 ; a project file's .plugins["netbird"]
(outcome ac-connect (attempted) false)                   ; the container's AnyConnect connection
(outcome ac-login-made (before-container) false)         ; the host's login to the server
(outcome login-in-container (never) false)               ; whether the AnyConnect username and password enter it
(outcome password-sent-to (server-alone) false)          ; where the password goes, and on no command line
(outcome cookie-in (credentials-file) false)             ; how the session's cookie reaches the container
(outcome ac-server (fingerprint-pinned) false)           ; which server the container connects to
(outcome ac-routing (split-only) false)                  ; what goes through the tunnel
(outcome ac-dns (split-only) false)                      ; which names the VPN's DNS resolves
(outcome in-container-stop (stops) false)                ; the run stops in the container before the agent starts
(outcome ac-tunnel (disconnected) false)                 ; the tunnel of a full-tunnel server with no routes
(outcome ac-brief (routed unreachable) (and ac up (not (and ac-connected ac-full)))) ; what the agent is told of the VPN
(outcome ac-run (goes-on) false)                         ; the run after a failed connection
(outcome logout (session) false)                         ; what the host ends at the run's end
(outcome logout-failure (warn-go-on) false)              ; what a failed logout does
(outcome cookie-lifetime (beyond-24h-accepted) false)    ; SEC-79's exception to SEC-10

(outcome ast-runs (no) false)                            ; agent-status for an agent without the feature
(outcome terminal-var (working question idle) (and ast-on terminal-ok (not (= hook h-none)))) ; agent_status
(outcome hook-failure (silent) false)                    ; the hook where the terminal cannot be told
(outcome post (sent none) false)                         ; the webhook's POST on a change of status
(outcome body (generic google-chat) false)               ; the POST's body

(outcome data (mounted) false)                           ; the project's data directory at /data
(outcome data-mode (read-only read-write-as-user) (and dm up)) ; what the agent may do to /data

(outcome docker-daemon (own-under-sysbox) false)         ; the Docker the agent gets
(outcome dockerd-failure (warn-go-on) false)             ; a daemon that does not come up
(outcome resolver-warning (once-go-on none) (and docker up))  ; what the boot says of the resolver of that Docker's containers
(outcome kvm-device (passed) false)                      ; /dev/kvm in the container
(outcome qemu (shipped) false)                           ; QEMU in the image
(outcome kvm-access (agent-opens-briefed) false)         ; the agent user's access to /dev/kvm, and its briefing
(outcome inside-limits (none-relied-on) false)           ; limits inside the container with Docker on

; --- REQUIREMENTS.md: Plugins › ca-certs ------------------------------------------------------------------------

(not-modelled CA-01@9f6a025bde3f "off by default and for every agent: PLG-02 and PLG-08 in the configuration's model")
(clause CA-02@aef8c9543b96 (and ca up) (certificates installed))
(clause CA-03@cdc4a647b4b7 (and ca up) (ca-env bundle))
(clause CA-04@d50d701efa8d (and ca (not ca-dir-ok)) (startup stops))
(clause CA-05@641e09182ecf (and ca ca-junk) (non-certificate skipped-warned))

; --- REQUIREMENTS.md: Plugins › vpn -----------------------------------------------------------------------------

(not-modelled VPN-01@ced1b14d507b "when the plugin runs and for every agent: PLG-04, PLG-05 and PLG-08 in the configuration's model")
(clause VPN-02@b8058456e359 (and vpn up) (services each-on-its-own))
(clause VPN-03@332d806c5fad bad-entry (startup stops))
(clause VPN-04@5e9a6582b774 auth-bad (startup stops))
(not-modelled VPN-08@2393c7856542 "the authentication types that are declared: a standalone fact of the manifest, no outcome of a run")
(clause VPN-05@ed7d99c0f0dc (and vpn up) (tun-device added))
(clause VPN-06@741cf55c74d3 (and vpn (not tun)) (startup stops))
(clause VPN-07@9b0af954b2b9 old-section (old-section-read never))

; --- REQUIREMENTS.md: Plugins › vpn › NetBird -------------------------------------------------------------------

(clause NB-02@ccf832933fd8 (and nb up) (enrolment attempted))
(clause NB-03@d5096f7a5706 (and pat up) (setup-key minted-single-use))
(clause NB-08@9b330ae796a2 (and pat (not groups-ok)) (startup stops))
(clause NB-09@2540e3b3ee75 (and pat (not expiry-ok)) (startup stops))
(clause NB-10@95bf671e14d2 (and pat (not server-ok)) (startup stops))
(clause NB-04@fbdff8744d34 pat (pat-in-container never))
(clause NB-11@13730c9a4af5 pat (pat-sent-to api-alone))
(clause NB-05@8d5123d5cdcd (and minted run-ends) (teardown key-and-peers))
(clause NB-05@8d5123d5cdcd delete-fails (teardown-failure warn-go-on))
(clause NB-06@0dbbb6a0a889 (and nb (= nb-auth a-key)) (startup stops))
(clause NB-14@bee802236226 (and minted up) (setup-key-in credentials-file))
(clause NB-12@4e1424f95f23 enrol-fails (nb-run goes-on) (nb-brief unreachable))
(clause NB-13@43752123b9bb (and nb up (not enrol-fails)) (nb-brief peer-name))

; --- REQUIREMENTS.md: Plugins › vpn › AnyConnect ----------------------------------------------------------------

(clause AC-01@57ebe0c966fd (and ac up) (ac-connect attempted))
(clause AC-02@40c7c4b3c2a5 (and ac (not ac-server-ok)) (startup stops))
(clause AC-17@04ff4078fed0 (and ac (not openconnect)) (startup stops))
(clause AC-03@39b988220085 (and ac up) (ac-login-made before-container))
(clause AC-04@e8f344826909 ac (login-in-container never))
(clause AC-05@34716ca35e8b ac (password-sent-to server-alone))
(clause AC-06@c8d3bd109038 (and ac (= ac-login l-more)) (startup stops))
(clause AC-07@c72c94c4c0de (and ac (= ac-login l-failed)) (startup stops))
(clause AC-08@387f0b105dbf (and ac up) (cookie-in credentials-file))
(clause AC-09@854de9472f9f (and ac up) (ac-server fingerprint-pinned))
(clause AC-10@4c6a7b6f4361 ac-connected (ac-routing split-only))
(clause AC-11@855edb4de1e2 ac-connected (ac-dns split-only))
(clause AC-12@3a50dbc88d20 (and ac (not ac-lists-ok)) (startup stops))
(clause AC-13@0a55524b414e (and ac-connected ac-full) (ac-tunnel disconnected) (in-container-stop stops))
(clause AC-14@f244d9833a0d (and ac up ac-connect-fails) (ac-run goes-on) (ac-brief unreachable))
(clause AC-15@922d69ec34a2 (and ac-connected (not ac-full)) (ac-brief routed))
(clause AC-16@95031f4ad113 (and ac up run-ends) (logout session))
(clause AC-16@95031f4ad113 logout-fails (logout-failure warn-go-on))

; --- SECURITY.md: Plugins › vpn ---------------------------------------------------------------------------------

(clause SEC-79@b39b6b89c267 (and ac up) (cookie-in credentials-file) (cookie-lifetime beyond-24h-accepted))
(not-modelled SEC-80@ebb8d24bd119 "what the documentation says of an AnyConnect service: a standalone fact, cannot conflict")

; --- REQUIREMENTS.md: Plugins › agent-status --------------------------------------------------------------------

(clause AST-01@14bb22040f43 (and ast (not featured)) (ast-runs no))
(clause AST-02@3394c02ecb73 (and ast-on terminal-ok (or (= hook h-prompt) (= hook h-tool))) (terminal-var working))
(clause AST-02@3394c02ecb73 (and ast-on terminal-ok (or (= hook h-question) (= hook h-permission))) (terminal-var question))
(clause AST-02@3394c02ecb73 (and ast-on terminal-ok (= hook h-stop)) (terminal-var idle))
(clause AST-06@0eeca3388068 (and ast-on (not terminal-ok) (not (= hook h-none))) (hook-failure silent))
(clause AST-03@66299c6ae4d4 (and ast-on webhook (or (= change sc-idle) (= change sc-question))) (post sent))
(clause AST-03@66299c6ae4d4 (and ast-on webhook (= change sc-startup-idle)) (post none))
(clause AST-04@4d26ed78e56e (and ast-on webhook (or (= change sc-idle) (= change sc-question)) (not google)) (body generic))
(clause AST-05@02de3ff8de43 (and ast-on webhook (or (= change sc-idle) (= change sc-question)) google) (body google-chat))

; --- REQUIREMENTS.md: Plugins › data-mounts ---------------------------------------------------------------------

(clause DM-01@ed955fea3243 (and dm up) (data mounted))
(clause DM-02@98e0423613ff (and dm up read-only) (data-mode read-only))
(clause DM-03@089ea3f68e52 (and dm up (not read-only)) (data-mode read-write-as-user))
(not-modelled DM-05@636639852281 "what the documentation says of where a project's data lies: a standalone fact, cannot conflict")

; --- REQUIREMENTS.md: Plugins › virtualization ------------------------------------------------------------------

(not-modelled VIRT-01@3e626489faee "when the plugin runs: PLG-04 and PLG-05 in the configuration's model, whatever the role")
(clause VIRT-02@ffa4832d8ddd (and docker up) (docker-daemon own-under-sysbox))
(clause VIRT-03@6701fedf94ca (and docker (not sysbox)) (startup stops))
(not-modelled VIRT-10@c8a9be1af06f "what names a container inside the sandbox resolves: a standalone fact, no outcome of a start")
(clause VIRT-11@0f18a3b8bfc7 resolver-fails (resolver-warning once-go-on) (docker-daemon own-under-sysbox))
(clause VIRT-11@0f18a3b8bfc7 (and docker up (not resolver-fails)) (resolver-warning none))
(clause VIRT-08@cc34a2567b54 dockerd-fails (dockerd-failure warn-go-on))
(clause VIRT-05@cc4779acc77d (and kvm up) (kvm-device passed))
(clause VIRT-07@9e5da23f4bab (and kvm up) (qemu shipped))
(clause VIRT-06@44bdc64acbf3 (and kvm (not kvm-dev)) (startup stops))
(clause VIRT-09@f27fcab975ca (and kvm up) (kvm-access agent-opens-briefed))

; --- SECURITY.md: Plugins › virtualization ----------------------------------------------------------------------

(clause VIRT-04@38257186c5d3 (and docker up) (inside-limits none-relied-on))

; --- waivers --------------------------------------------------------------------------------------------------

(waive redundancy AC-08@387f0b105dbf "SEC-79 states the cookie's handover again, in SECURITY.md, as the exception to SEC-10; kept so the two cannot part")
