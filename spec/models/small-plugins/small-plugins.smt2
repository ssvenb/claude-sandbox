; The small plugins' model (SPEC-45): one run of the sandbox with the ca-certs, netbird, agent-status,
; data-mounts and virtualization plugins, each enabled or not: the checks their host stages make at the
; run's start, what the run's container then gets, and, as the run goes on, the agent's status changes,
; the NetBird enrolment and the run's end. FORMAL_MODEL.md says how it is read.
;
; A situation is which of the plugins the run's configuration enables and their settings, what the host
; has (the certificates directory, /dev/net/tun, Sysbox, /dev/kvm), what the NetBird management server
; answers, and what happens in the run: the agent's last hook event and whether its terminal can be
; written to, a change of a session's status the web UI sees, the enrolment, the Docker daemon's start,
; the run's end. "Stop the run with an error message" is a stop: the run's container does not start.

(sections
  "REQUIREMENTS.md: Plugins › ca-certs"
  "REQUIREMENTS.md: Plugins › netbird"
  "REQUIREMENTS.md: Plugins › agent-status"
  "REQUIREMENTS.md: Plugins › data-mounts"
  "REQUIREMENTS.md: Plugins › virtualization"
  "SECURITY.md: Plugins › virtualization")

; --- the situation: ca-certs ---------------------------------------------------------------------------------

(declare-const ca Bool)              ; the run's configuration switches ca-certs on
(declare-const ca-dir-ok Bool)       ; its certificates directory is a directory with a file openssl reads as a certificate
(declare-const ca-junk Bool)         ; … and a file openssl reads as none

; --- the situation: netbird ----------------------------------------------------------------------------------

(declare-const nb Bool)              ; the run's configuration switches netbird on
(declare-const tun Bool)             ; the host has /dev/net/tun
(declare-datatype NbAuth ((a-pat) (a-key)))   ; NB_AUTH's type: a netbird-pat or a netbird-setup-key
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

; --- the situation: agent-status -----------------------------------------------------------------------------

(declare-const ast Bool)             ; the run's configuration switches agent-status on
(declare-const claude Bool)          ; the run's agent is claude
(declare-datatype Hook ((h-none) (h-prompt) (h-tool) (h-question) (h-permission) (h-stop)))   ; the agent's last hook event
(declare-const hook Hook)
(declare-const terminal-ok Bool)     ; the agent's terminal can be written to
(declare-const webhook Bool)         ; `webhook` is set
(declare-const web-session Bool)     ; the run is a session the web UI runs
(declare-datatype Change ((sc-none) (sc-idle) (sc-startup-idle) (sc-question) (sc-working)))   ; a change of the session's status
(declare-const change Change)
(declare-const google Bool)          ; `webhookType` is google-chat (else generic, the default)

(define-fun ast-on () Bool (and ast claude))
(assert (=> (not ast-on) (= hook h-none)))
(assert (=> (not web-session) (= change sc-none)))

; --- the situation: data-mounts and virtualization -------------------------------------------------------------

(declare-const dm Bool)              ; the run's configuration switches data-mounts on
(declare-const read-only Bool)       ; its `readOnly` is true

(declare-const docker Bool)          ; virtualization's `docker` is on
(declare-const kvm Bool)             ; virtualization's `kvm` is on
(declare-const sysbox Bool)          ; the host's Docker answers and lists sysbox-runc
(declare-const kvm-dev Bool)         ; the host has the character device /dev/kvm
(declare-const dockerd-fails Bool)   ; the sandbox's own Docker daemon exits, or does not answer within 30 s

(assert (=> dockerd-fails docker))

; --- the run --------------------------------------------------------------------------------------------------

; Where the run stops at its start: CA-04, NB-06..NB-10, VIRT-03, VIRT-06.
(define-fun stops () Bool
  (or (and ca (not ca-dir-ok))
      (and nb (not tun))
      (and nb (= nb-auth a-key))
      (and pat (or (not groups-ok) (not expiry-ok) (not server-ok)))
      (and docker (not sysbox))
      (and kvm (not kvm-dev))))
(define-fun up () Bool (not stops))   ; the run's container starts

(assert (=> enrol-fails (and nb up)))
(assert (=> dockerd-fails up))
(assert (=> (not up) (and (= hook h-none) (= change sc-none))))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------------

(outcome startup (stops) false)                          ; the run stops with an error message at its start

(outcome certificates (installed) false)                 ; the directory's certificates in the trust stores
(outcome ca-env (bundle) false)                          ; NODE_EXTRA_CA_CERTS, SSL_CERT_FILE, REQUESTS_CA_BUNDLE
(outcome non-certificate (skipped-warned) false)         ; a file of the directory that is no certificate

(outcome enrolment (attempted) false)                    ; the container's own peer
(outcome setup-key (minted-single-use) false)            ; the key the host mints with a netbird-pat
(outcome pat-in-container (never) false)                 ; whether the PAT enters the container
(outcome pat-sent-to (api-alone) false)                  ; where the PAT goes
(outcome setup-key-in (credentials-file) false)          ; how the run's setup key reaches the container
(outcome nb-brief (peer-name unreachable) (and nb up))   ; what the agent is told of the mesh
(outcome nb-run (goes-on) false)                         ; the run after a failed enrolment
(outcome teardown (key-and-peers) false)                 ; what the host deletes at the run's end
(outcome teardown-failure (warn-go-on) false)            ; what a failed deletion does

(outcome ast-runs (no) false)                            ; agent-status for an agent other than claude
(outcome terminal-var (working question idle) (and ast-on terminal-ok (not (= hook h-none)))) ; agent_status
(outcome hook-failure (silent) false)                    ; the hook where the terminal cannot be told
(outcome post (sent none) false)                         ; the webhook's POST on a change of status
(outcome body (generic google-chat) false)               ; the POST's body

(outcome data (mounted) false)                           ; the project's data directory at /data
(outcome data-mode (read-only read-write-as-user) (and dm up)) ; what the agent may do to /data

(outcome docker-daemon (own-under-sysbox) false)         ; the Docker the agent gets
(outcome dockerd-failure (warn-go-on) false)             ; a daemon that does not come up
(outcome kvm-device (passed) false)                      ; /dev/kvm in the container
(outcome qemu (shipped) false)                           ; QEMU in the image
(outcome kvm-access (agent-opens-briefed) false)         ; the agent user's access to /dev/kvm, and its briefing
(outcome inside-limits (none-relied-on) false)           ; limits inside the container with Docker on

; --- REQUIREMENTS.md: Plugins › ca-certs ------------------------------------------------------------------------

(not-modelled CA-01@9f6a025bde3f "off by default and for every agent: PLG-02 and PLG-08 in the configuration's model")
(clause CA-02@3828e0acc8ee (and ca up) (certificates installed))
(clause CA-03@cdc4a647b4b7 (and ca up) (ca-env bundle))
(clause CA-04@a7c096555da2 (and ca (not ca-dir-ok)) (startup stops))
(clause CA-05@117ed3103f0d (and ca ca-junk) (non-certificate skipped-warned))

; --- REQUIREMENTS.md: Plugins › netbird -------------------------------------------------------------------------

(not-modelled NB-01@001e34755b52 "off by default and for every agent: PLG-02 and PLG-08 in the configuration's model")
(clause NB-02@dc3324dc332e (and nb up) (enrolment attempted))
(clause NB-07@6f8f548a307a (and nb (not tun)) (startup stops))
(clause NB-03@f21c1dd19ae0 (and pat up) (setup-key minted-single-use))
(clause NB-08@6e6a8576af77 (and pat (not groups-ok)) (startup stops))
(clause NB-09@87ac9d000ae2 (and pat (not expiry-ok)) (startup stops))
(clause NB-10@173259847d40 (and pat (not server-ok)) (startup stops))
(clause NB-04@6150c738a582 pat (pat-in-container never))
(clause NB-11@f59f750e32cc pat (pat-sent-to api-alone))
(clause NB-05@1bab070d7917 (and minted run-ends) (teardown key-and-peers))
(clause NB-05@1bab070d7917 delete-fails (teardown-failure warn-go-on))
(clause NB-06@151992a5d5e0 (and nb (= nb-auth a-key)) (startup stops))
(clause NB-14@722989b47f1b (and minted up) (setup-key-in credentials-file))
(clause NB-12@05001cd392a6 enrol-fails (nb-run goes-on) (nb-brief unreachable))
(clause NB-13@bd61995183fe (and nb up (not enrol-fails)) (nb-brief peer-name))

; --- REQUIREMENTS.md: Plugins › agent-status --------------------------------------------------------------------

(clause AST-01@80e774335e51 (and ast (not claude)) (ast-runs no))
(clause AST-02@3394c02ecb73 (and ast-on terminal-ok (or (= hook h-prompt) (= hook h-tool))) (terminal-var working))
(clause AST-02@3394c02ecb73 (and ast-on terminal-ok (or (= hook h-question) (= hook h-permission))) (terminal-var question))
(clause AST-02@3394c02ecb73 (and ast-on terminal-ok (= hook h-stop)) (terminal-var idle))
(clause AST-06@0eeca3388068 (and ast-on (not terminal-ok) (not (= hook h-none))) (hook-failure silent))
(clause AST-03@66299c6ae4d4 (and ast-on webhook (or (= change sc-idle) (= change sc-question))) (post sent))
(clause AST-03@66299c6ae4d4 (and ast-on webhook (= change sc-startup-idle)) (post none))
(clause AST-04@4d26ed78e56e (and ast-on webhook (or (= change sc-idle) (= change sc-question)) (not google)) (body generic))
(clause AST-05@02de3ff8de43 (and ast-on webhook (or (= change sc-idle) (= change sc-question)) google) (body google-chat))

; --- REQUIREMENTS.md: Plugins › data-mounts ---------------------------------------------------------------------

(clause DM-01@ea54a24eb1f9 (and dm up) (data mounted))
(clause DM-02@98e0423613ff (and dm up read-only) (data-mode read-only))
(clause DM-03@5451e1973243 (and dm up (not read-only)) (data-mode read-write-as-user))

; --- REQUIREMENTS.md: Plugins › virtualization ------------------------------------------------------------------

(not-modelled VIRT-01@3e626489faee "when the plugin runs: PLG-04 and PLG-05 in the configuration's model, whatever the role")
(clause VIRT-02@ffa4832d8ddd (and docker up) (docker-daemon own-under-sysbox))
(clause VIRT-03@6701fedf94ca (and docker (not sysbox)) (startup stops))
(clause VIRT-08@cc34a2567b54 dockerd-fails (dockerd-failure warn-go-on))
(clause VIRT-05@cc4779acc77d (and kvm up) (kvm-device passed))
(clause VIRT-07@9e5da23f4bab (and kvm up) (qemu shipped))
(clause VIRT-06@af654223605f (and kvm (not kvm-dev)) (startup stops))
(clause VIRT-09@9485e415bba7 (and kvm up) (kvm-access agent-opens-briefed))

; --- SECURITY.md: Plugins › virtualization ----------------------------------------------------------------------

(clause VIRT-04@38257186c5d3 (and docker up) (inside-limits none-relied-on))
