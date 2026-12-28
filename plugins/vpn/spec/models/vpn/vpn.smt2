; The part of the model `small-plugins` of before step 6.1 that is `plugins/vpn`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Plugins › vpn"
  "REQUIREMENTS.md: Plugins › vpn › NetBird"
  "REQUIREMENTS.md: Plugins › vpn › AnyConnect"
  "SECURITY.md: Plugins › vpn")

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
; --- the situation: what a plugin is switched on for ------------------------------------------------------------

(declare-const other-stop Bool)
(define-fun stops () Bool (or bad-entry auth-bad (and vpn (not tun)) (and nb (= nb-auth a-key)) (and ac (or (not ac-server-ok) (not ac-lists-ok) (not openconnect) (not (= ac-login l-ok)))) (and pat (or (not groups-ok) (not expiry-ok) (not server-ok))) other-stop))
(define-fun up () Bool (not stops))   ; the run's container starts

(assert (=> enrol-fails (and nb up)))
(assert (=> ac-connect-fails (and ac up)))
(define-fun ac-connected () Bool (and ac up (not ac-connect-fails)))
(define-fun ac-full () Bool (and (not ac-split) (not ac-routes)))     ; nothing to route but a full tunnel (AC-13)
(assert (=> logout-fails (and ac up run-ends)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------------

(outcome startup (stops) false)                          ; the run stops with an error message at its start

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

; --- waivers --------------------------------------------------------------------------------------------------

(waive redundancy AC-08@387f0b105dbf "SEC-79 states the cookie's handover again, in SECURITY.md, as the exception to SEC-10; kept so the two cannot part")
