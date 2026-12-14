; The gcp-vm plugin's model (SPEC-38): one run of the sandbox with the gcp-vm plugin enabled, and one event
; in it, as clauses "condition over situation variables → outcome values". FORMAL_MODEL.md says how it is
; read.
;
; A situation is what the run's start finds (the `auth` and `vmAuth` authentications, `region`, where the
; project comes from, `ssh` on the host, `$TMPDIR/gcp-vm-<uid>`, an earlier broker of the run, whether the
; broker starts and its socket appears, a VM of the run left from before, a VM another run left) and one
; event: the run's start itself, or, in a run that went on, one `vm` command (`up`, `quota`, `status`,
; `down`, `proxy`), one call of the `start` or `status` tool, one beat of the broker's idle watch, or the
; run's end. "Stop the run with an error message" is a stop: the run's container does not start. The other
; plugins' and the core's share of a run (the configuration checks before the plugin's own, the
; authentication file, the mount itself) are the other models'.

(sections
  "REQUIREMENTS.md: Plugins › gcp-vm"
  "REQUIREMENTS.md: Plugins › gcp-vm › VM and agent tools"
  "REQUIREMENTS.md: Plugins › gcp-vm › Broker"
  "REQUIREMENTS.md: Plugins › gcp-vm › Zones"
  "REQUIREMENTS.md: Plugins › gcp-vm › Web UI"
  "REQUIREMENTS.md: Plugins › gcp-vm › SSH"
  "REQUIREMENTS.md: Plugins › gcp-vm › VM lifetime"
  "REQUIREMENTS.md: Plugins › gcp-vm › VM service account"
  "REQUIREMENTS.md: Plugins › gcp-vm › Setup and required permissions"
  "SECURITY.md: Plugins › gcp-vm")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((e-start) (e-up) (e-quota) (e-status) (e-down) (e-proxy)
                         (e-tool-start) (e-tool-status) (e-tick) (e-end)))
(declare-const ev Event)

; The run's start.
(declare-const sa-ok Bool)          ; `auth`'s serviceAccount is a service account's email
(declare-const region-ok Bool)      ; `region` is a region's name
(declare-const proj-setting Bool)   ; `project` is set
(declare-const proj-auth Bool)      ; `auth`'s authentication has a `project`
(declare-const proj-email Bool)     ; its serviceAccount's email is `…@<project>.iam.gserviceaccount.com`
(declare-const cred-set Bool)       ; `auth`'s credentialFile is set
(declare-const cred-readable Bool)  ; and can be read
(declare-const vmauth-set Bool)     ; `vmAuth` is set
(declare-const vmauth-ok Bool)      ; its serviceAccount is a service account's email
(declare-const same-sa Bool)        ; `vmAuth`'s serviceAccount is `auth`'s (SEC-69)
(declare-const host-ssh Bool)       ; `ssh` is on the host's PATH
(declare-const dir-ok Bool)         ; `$TMPDIR/gcp-vm-<uid>` is a directory of the user's, no symbolic link
(declare-const earlier Bool)        ; an earlier broker of this run is still running (the run resumed)
(declare-const broker-ok Bool)      ; the broker mints its token and Compute Engine answers its look (VM-84)
(declare-const sock-in-time Bool)   ; its socket appears within 30 s
(declare-const found Bool)          ; the look finds a VM of the run's (left from before)
(declare-const found-running Bool)  ; that VM is RUNNING
(declare-const keys-kept Bool)      ; the run's SSH keys are the ones that VM was made with
(declare-const orphan Bool)         ; a VM with this host's and user's label whose run has no live broker

(define-fun no-project () Bool (not (or proj-setting proj-auth proj-email)))
; The plugin's own checks before it starts a broker: VM-109, VM-97, SEC-73.
(define-fun pre-fail () Bool
  (or (not sa-ok) (not region-ok) no-project (and cred-set (not cred-readable))
      (and vmauth-set (not vmauth-ok)) (not host-ssh) (not dir-ok)))
(define-fun stops () Bool (or pre-fail (not broker-ok) (not sock-in-time)))
(define-fun starting () Bool (= ev e-start))
(define-fun brokered () Bool (and starting (not pre-fail)))     ; a broker is started (VM-58)
(define-fun broker-up () Bool (and brokered broker-ok))         ; and it got as far as its look (VM-84)

(assert (=> proj-email sa-ok))
(assert (=> (not cred-set) cred-readable))
(assert (=> (not vmauth-set) (and vmauth-ok (not same-sa))))
(assert (=> pre-fail (and broker-ok sock-in-time (not found) (not orphan))))  ; no broker, nothing it does
(assert (=> (not broker-ok) (and (not found) (not orphan))))                  ; the look did not answer
(assert (=> (not found) (and (not found-running) keys-kept)))
; The earlier broker's VM is the run's, sandbox-vm-<RUN_ID>: the look finds it.
(assert (=> (and earlier (not pre-fail) broker-ok) found))
; Every other event comes in a run that went on.
(assert (=> (not starting) (not stops)))

; One `vm` command or tool call, or one beat of the idle watch, or the run's end.
(declare-const vm-exists Bool)      ; the run has a VM (the broker holds it as the run's)
; Before `vm up` creates anything.
(declare-const zones-perm Bool)     ; the broker may list zones (compute.zones.list)
(declare-const zones-fail Bool)     ; listing the zones (or the region's, VM-91) is refused or fails otherwise
(declare-const no-up Bool)          ; the region has no zone UP
(declare-const type-nowhere Bool)   ; no zone of the region offers the machine type
(declare-const quota-fail Bool)     ; reading the machine type or the quota is refused or fails otherwise
(declare-const quota-full Bool)     ; the quota check finds no room
; What creating the VM ends with: the first zone not out of the machine type, or every zone out of it.
(declare-datatype Loop ((z-created) (z-all-out) (z-quota) (z-sa) (z-other) (z-not-ready) (z-hostkey)))
(declare-const loop Loop)
(declare-const some-out Bool)       ; a zone before it was out of the machine type
(declare-const del-ok Bool)         ; Compute Engine deletes the VM `vm down` asks it to
(declare-const port-ok Bool)        ; the VM's port 22 answers the broker within 60 s
; The tools.
(declare-const start-running Bool)  ; a start the `start` tool began is still running
(declare-datatype Last ((l-none) (l-ok) (l-quota) (l-capacity) (l-other)))
(declare-const last Last)           ; how the last start ended
(declare-const room-now Bool)       ; `vm quota` exits 0 now
; The idle watch.
(declare-const connected Bool)      ; an `ssh vm` connection is open
(declare-const look-due Bool)       ; a minute has passed since the broker's last look
(declare-const look-found Bool)     ; the look finds a process of the agent's
(declare-const idle5 Bool)          ; 5 minutes since the VM was ready, a connection closed, or a look found one
(declare-const gone Bool)           ; Compute Engine reports the VM gone, STOPPING or TERMINATED

(assert (=> no-up (and zones-perm (not zones-fail))))
(assert (=> (or type-nowhere quota-fail) (not quota-full)))
(assert (=> (= loop z-all-out) some-out))
(assert (=> (= loop z-sa) vmauth-set))
; A VM the run has was made by VM-61, which SEC-69 forbids with the broker's own account.
(assert (=> vm-exists (not same-sa)))
(assert (=> (not vm-exists) (and (not connected) (not gone))))
(assert (=> connected (not look-due)))           ; the broker looks only while nothing is connected
(assert (=> (and look-due look-found) (and (not idle5) (not gone)))) ; a process just found: not idle, not gone
(assert (=> (not look-due) (not look-found)))

(define-fun up () Bool (= ev e-up))
(define-fun fresh () Bool (and up (not vm-exists)))                       ; a `vm up` that makes a VM
(define-fun pre-up-stop () Bool (or same-sa zones-fail no-up type-nowhere quota-fail))
(define-fun reach-loop () Bool (and fresh (not pre-up-stop) (not quota-full)))
(define-fun created () Bool (and reach-loop (= loop z-created)))
(define-fun relays () Bool (and (= ev e-proxy) vm-exists port-ok))
(define-fun tick () Bool (and (= ev e-tick) vm-exists (not connected)))
(define-fun idle-tool () Bool (and (= ev e-tool-status) (not start-running) (not vm-exists)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome startup (stops) false)                         ; the run stops with an error message at its start
(outcome broker (one) false)                            ; the plugin starts the run's broker
(outcome earlier-broker (stopped) false)                ; what becomes of an earlier broker of the run
(outcome project (setting auth-field email) (and starting (not stops)))  ; where the VMs' project comes from
(outcome identity (credential-file adc) brokered)       ; what the broker mints its token with
(outcome container-gets (socket-dir-ro) false)          ; what of the broker the container gets
(outcome state-dir (private) false)                     ; the run's directory's parent, mode 0700 and the user's
(outcome broker-key (host-only) false)                  ; where the broker's SSH key goes
(outcome found-vm (kept deleted) (and broker-up found)) ; what becomes of the run's VM found at the start
(outcome sweep (deletes) false)                         ; another run's VM left without a broker
(outcome exit (e0 e1 e3 e4)
  (or up (= ev e-quota) (= ev e-status) (= ev e-down) (and (= ev e-proxy) (not relays))))
(outcome vm-after (exists none) (or up (= ev e-down) (and (= ev e-end) vm-exists)))  ; the run's VM after it
(outcome quota-checked (yes) false)                     ; `vm up` ran the quota check before creating
(outcome zones-tried (up-only all-listed) reach-loop)   ; which of the region's zones `vm up` tries
(outcome next-zone (yes) false)                         ; `vm up` moved on from a zone out of the machine type
(outcome vm-identity (none vmauth) created)             ; the service account the VM is made with
(outcome host-key (api-verified) false)                 ; how the VM's SSH host key is known
(outcome delete-wait (waits no-wait) false)             ; whether deleting the VM waits for Compute Engine
(outcome relay (yes no) (= ev e-proxy))                 ; `vm proxy` connects to the VM's port 22
(outcome start-tool (launches nothing) (= ev e-tool-start)) ; what the `start` tool does
(outcome status-says (running up failed none) (= ev e-tool-status)) ; what the `status` tool says
(outcome advice (start-again no-room later) false)      ; what the `status` tool advises after a failed start
(outcome quota-asked (yes) false)                       ; the `status` tool ran `vm quota`
(outcome look (yes) false)                              ; the broker logs in and counts the agent's processes
(outcome watch (kept none) false)                       ; whether the run keeps its VM after a beat of the idle watch
(outcome run-dir (removed) false)                       ; the run's directory, keys and log, at the run's end

; --- REQUIREMENTS.md: Plugins › gcp-vm -------------------------------------------------------------------

(not-modelled VM-01@caa66cbb8a7c "the plugin's default and its agents are the configuration's (Enabling plugins); this model is of a run with it enabled")
(not-modelled VM-99@d9c24c6b175d "what the image holds, a standalone fact of the build: no outcome of a run")

; --- REQUIREMENTS.md: Plugins › gcp-vm › VM and agent tools ----------------------------------------------

(not-modelled VM-50@37d61d0ea8bc "what the plugin provides, in sum: at most one VM is VM-115's answer to a second `vm up`")
(not-modelled VM-51@dafa2b964a68 "which settings scope each key is read from: the configuration's (Plugin settings); a standalone fact")
(clause VM-110@32b5f80a5cf6 (and starting (not stops) proj-setting) (project setting))
(clause VM-110@32b5f80a5cf6 (and starting (not stops) (not proj-setting) proj-auth) (project auth-field))
(clause VM-110@32b5f80a5cf6 (and starting (not stops) (not proj-setting) (not proj-auth) proj-email) (project email))
(not-modelled VM-52@8c090c487368 "which tools the agent gets, a standalone fact: no outcome of a run")
(clause VM-53@8ea933a06c1c (and (= ev e-tool-start) (not vm-exists) (not start-running)) (start-tool launches))
(clause VM-113@0bca8b77352e (and (= ev e-tool-start) (or vm-exists start-running)) (start-tool nothing))
(clause VM-54@5f035e87b478 (and (= ev e-tool-status) start-running) (status-says running))
(clause VM-54@5f035e87b478 (and (= ev e-tool-status) (not start-running) vm-exists) (status-says up))
(clause VM-54@5f035e87b478 (and idle-tool (or (= last l-quota) (= last l-capacity) (= last l-other))) (status-says failed))
(clause VM-54@5f035e87b478 (and idle-tool (or (= last l-none) (= last l-ok))) (status-says none))
(not-modelled VM-55@21cbb3db5b0b "how the agent reaches the VM, its user and sudo: the VM's contents (VM-74), no outcome of a run")
(not-modelled VM-56@f2369fef0fde "what the tools' descriptions say, a standalone fact")
(not-modelled VM-57@36f563f3def4 "what the tools' descriptions add from `briefing`, a standalone fact")

; --- REQUIREMENTS.md: Plugins › gcp-vm › Broker ----------------------------------------------------------

(clause VM-58@92f9ef2dbb77 brokered (broker one))
(clause VM-109@cf343b39d81f (and starting
                      (or (not sa-ok) (not region-ok) no-project (and cred-set (not cred-readable))
                          (and vmauth-set (not vmauth-ok))))
  (startup stops))
(clause VM-97@026ffc2ccd0a (and starting (not host-ssh)) (startup stops))
(clause VM-111@af8569142dca (and brokered (or (not broker-ok) (not sock-in-time))) (startup stops))
(clause VM-122@9cbca63dc83e (and brokered earlier) (earlier-broker stopped))
(clause VM-112@9b352d580afd (= ev e-end) (run-dir removed))
(not-modelled VM-60@3d94b702d0dc "a command on the agent's PATH, a standalone fact of the image")
(clause VM-61@f6ee91e2326a created (exit e0) (vm-after exists))
(clause VM-115@ff56879f88f7 (and up vm-exists) (exit e0) (vm-after exists))
(clause VM-116@1a186527e0aa (and reach-loop (= loop z-not-ready)) (exit e1) (vm-after none))
(clause VM-62@5aaccdcbfe71 (and (= ev e-quota) (not zones-fail) (not type-nowhere) (not quota-fail) (not quota-full)) (exit e0))
(clause VM-62@5aaccdcbfe71 (and (= ev e-quota) (not zones-fail) (not type-nowhere) (not quota-fail) quota-full) (exit e3))
(clause VM-124@9cdf85dca5c1 (and (= ev e-quota) (or zones-fail type-nowhere quota-fail)) (exit e1))
(clause VM-63@8b0bbf44b40c (= ev e-status) (exit e0))
(clause VM-64@db5704b1e384 (and (= ev e-down) vm-exists del-ok) (exit e0) (vm-after none) (delete-wait waits))
(clause VM-64@db5704b1e384 (and (= ev e-down) (not vm-exists)) (exit e0) (vm-after none))
(clause VM-119@2885d6da71e9 (and (= ev e-down) vm-exists (not del-ok)) (exit e1) (vm-after exists))
(clause VM-65@383155ab2d64 (and fresh (not pre-up-stop) (or quota-full (and reach-loop (= loop z-quota))))
  (exit e3) (vm-after none))
(clause VM-66@80c47ec54819 (and idle-tool (= last l-quota)) (quota-asked yes))
(clause VM-66@80c47ec54819 (and idle-tool (= last l-quota) room-now) (advice start-again))
(clause VM-66@80c47ec54819 (and idle-tool (= last l-quota) (not room-now)) (advice no-room))
(clause VM-114@047b07cff3e1 (and idle-tool (= last l-capacity)) (advice later))

; --- REQUIREMENTS.md: Plugins › gcp-vm › Zones -----------------------------------------------------------

(clause VM-67@523f04540471 (and reach-loop zones-perm) (zones-tried up-only))
(clause VM-117@51189e1eb50d (and fresh no-up) (exit e1) (vm-after none))
(clause VM-118@d21a979c9028 (and fresh type-nowhere) (exit e1) (vm-after none))
(clause VM-123@d0a6cd545401 (and fresh (or zones-fail quota-fail)) (exit e1) (vm-after none))
(clause VM-68@b9e338e2d5b6 (and reach-loop some-out) (next-zone yes))
(clause VM-69@c7e34ed10711 (and reach-loop (= loop z-other)) (exit e1) (vm-after none))
(clause VM-70@d45999f3042c (and reach-loop (= loop z-all-out)) (exit e4) (vm-after none))
(not-modelled VM-71@fff34d07c42c "which zone the broker's calls name, a standalone fact: no outcome of a run")

; --- REQUIREMENTS.md: Plugins › gcp-vm › Web UI ----------------------------------------------------------

(not-modelled VM-72@1891fbc28de1 "the chip follows the VM's existence, which vm-after and watch decide; how the web UI draws it is the web UI's")
(not-modelled VM-102@d00444517a81 "where a click on the chip leads, a standalone fact of the web UI")

; --- REQUIREMENTS.md: Plugins › gcp-vm › SSH -------------------------------------------------------------

(clause VM-76@4eaaee2fbaee relays (relay yes))
(clause VM-120@da5d7e2a2f91 (and (= ev e-proxy) (or (not vm-exists) (not port-ok))) (relay no) (exit e1))
(not-modelled VM-77@c9c1d9f0a61a "the VM's external address and tag, a standalone fact of the VM's request")

; --- REQUIREMENTS.md: Plugins › gcp-vm › VM lifetime -----------------------------------------------------

(clause VM-79@3db1e5cc966e (and tick idle5) (watch none))
(clause VM-80@bb68aa60ff30 (and tick look-due) (look yes))
(clause VM-80@bb68aa60ff30 (and tick look-due look-found) (watch kept))
(clause VM-121@bb9ca32346b3 (and tick look-due (not look-found) gone) (watch none))
(clause VM-81@ab61f8788ec7 (and (= ev e-end) vm-exists) (vm-after none) (delete-wait no-wait))
(clause VM-81@ab61f8788ec7 (and brokered earlier) (found-vm deleted))
(not-modelled VM-82@4e50072be34f "Google's own limit on the VM, set in its request: it holds whatever the host does, no outcome the broker decides")
(clause VM-83@dc83ebfea033 (and broker-up orphan) (sweep deletes))
(clause VM-84@8543ce816bfd (and broker-up found found-running keys-kept (not earlier)) (found-vm kept))
(clause VM-84@8543ce816bfd (and broker-up found (not (and found-running keys-kept (not earlier)))) (found-vm deleted))
(not-modelled VM-85@03146d8dc669 "the boot disk's type, size, image and auto-delete, a standalone fact of the VM's request")

; --- REQUIREMENTS.md: Plugins › gcp-vm › VM service account ----------------------------------------------

(clause VM-86@ac74368b549a (and created (not vmauth-set)) (vm-identity none))
(clause VM-87@b82d8ea2d085 (and created vmauth-set) (vm-identity vmauth))
(clause VM-88@5a2b74e484e1 (and reach-loop (= loop z-sa)) (exit e1) (vm-after none))

; --- REQUIREMENTS.md: Plugins › gcp-vm › Setup and required permissions ----------------------------------

(not-modelled VM-89@8e2f15567f63 "what the user sets up once per GCP project, a precondition outside the sandbox")
(not-modelled VM-90@e71b308fa7b0 "the broker's IAM permissions, a precondition in Google Cloud; a missing one is VM-111's, VM-123's or VM-69's error")
(clause VM-91@d4937c7afaf7 (and reach-loop (not zones-perm)) (zones-tried all-listed))
(not-modelled VM-92@9861d5261620 "the VM's and disk's name, a standalone fact that IAM conditions rely on")
(not-modelled VM-93@eff9ba8573fd "permissions the broker does not need, a standalone fact")
(not-modelled VM-94@347d51a32b3d "a permission a custom image needs, a precondition in Google Cloud")
(not-modelled VM-95@2cc112d0df3d "the image's default, a standalone fact of the settings")
(not-modelled VM-104@9ef28eb10f88 "what the image must hold, a precondition the user meets")
(not-modelled VM-96@2bdff13b86c7 "which machine types work, a precondition the user meets")
(not-modelled VM-105@407200192eb9 "an organization policy, a precondition in Google Cloud")
(not-modelled VM-106@c68f35134c8f "where the broker logs, a standalone fact; its removal is VM-112's")

; --- SECURITY.md: Plugins › gcp-vm -----------------------------------------------------------------------

(clause VM-59@8b80d894d29f (and brokered cred-set) (identity credential-file))
(clause VM-59@8b80d894d29f (and brokered (not cred-set)) (identity adc))
(clause VM-101@77d1b89bf813 (and starting (not stops)) (container-gets socket-dir-ro))
(not-modelled VM-107@821aa8b79a73 "a summary of VM-59, VM-101, VM-86, VM-87 and SEC-69, whose clauses carry it")
(clause SEC-69@48182cf41ee9 (and up same-sa) (exit e1) (vm-after none))
(clause VM-108@a569902baee7 reach-loop (quota-checked yes))
(clause SEC-72@7ae7eb1e37a6 brokered (state-dir private))
(clause SEC-73@40720491a008 (and starting (not dir-ok)) (startup stops))
(clause VM-73@35f8993da92c brokered (broker-key host-only))
(not-modelled VM-74@2b7e7fe03615 "how the VM's users and keys are made, the VM's contents: no outcome of a run")
(not-modelled VM-75@f90a5f02d26a "a metadata key of the VM's request, a standalone fact")
(clause SEC-70@8ad1d1a66a7c created (host-key api-verified))
(clause SEC-71@064c8e638ad5 (and reach-loop (= loop z-hostkey)) (exit e1) (vm-after none))
