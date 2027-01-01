; The gcp-vm plugin's model (SPEC-38): one run of the sandbox with the gcp-vm plugin, its start on the
; host (the host stage's checks, the broker's start, a resumed run's VM from before, the sweep), and then
; at most one thing that happens in it: a `gcp` command the agent runs, a call of one of its two tools, a
; beat of the broker's idle watch, or the run's end. FORMAL_MODEL.md says how it is read.
;
; A situation is what the run's configuration gives the plugin (the `auth` authentication and its
; fields, `region`, `project`, `vmAuth`, `briefing`), what the host is like at the run's start (ssh, the
; directory the run's files go in, the broker's Google token, Compute Engine), what a resumed run finds,
; and, for the one thing that happens, what the broker knows at that moment (whether it has the run's VM,
; whether it answers at its address) and what Compute Engine answers. A `gcp up` that creates a VM is
; abstracted to the zone the broker's tries end in: the first zone that does not answer "out of the
; machine type" decides, and only where every zone does are they all out of it (VM-67, VM-68, VM-69).
; "The run stops with an error message" is a stop: the run's container does not start.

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

; --- the situation: the run's start ---------------------------------------------------------------------

(declare-const enabled Bool)         ; the run's configuration switches the plugin on
(declare-const sa-ok Bool)           ; the `auth` authentication has a serviceAccount …@….gserviceaccount.com (VM-111)
(declare-const region-ok Bool)       ; `region` is a region's name (VM-112)
(declare-const project-known Bool)   ; `project`, the authentication's `project` or its address gives the project (VM-113)
(declare-const cred-file Bool)       ; the authentication's `credentialFile` is set
(declare-const cred-unreadable Bool) ; … and cannot be read (VM-114)
(declare-const vmauth-set Bool)      ; `vmAuth` is set
(declare-const vmauth-ok Bool)       ; … and its authentication has a serviceAccount …@….gserviceaccount.com (VM-115)
(declare-const sa-self Bool)         ; … and that serviceAccount is the `auth` authentication's own (SEC-69)
(declare-const earlier Bool)         ; a broker of the same run from before still ran as the run was opened (VM-58)
(declare-const token-ok Bool)        ; the broker obtains its Google access token (VM-116)
(declare-const resume-gce-ok Bool)   ; Compute Engine answers the broker's look for the run's VM from before (VM-116)
(declare-const broker-dies Bool)     ; the broker exits during its start for another reason
(declare-const port-late Bool)     ; the broker has not answered on its port 30 s after it started (VM-117)
(declare-const resumed Bool)         ; the run is a resumed one
(declare-const found Bool)           ; Compute Engine has the run's VM from before as the broker starts (VM-84)
(declare-const found-running Bool)   ; … and it is running
(declare-const keys-kept Bool)       ; the run's SSH keys and the VM's host keys from its creation are still in the run's directory
(declare-const orphans Bool)         ; VMs labelled with this host and user whose run has no running broker exist (VM-83)
(declare-const briefing-set Bool)    ; the project's `briefing` is set (VM-57)

(assert (=> (not cred-file) (not cred-unreadable)))
(assert (=> (not vmauth-set) (and vmauth-ok (not sa-self))))
(assert (=> sa-self (and sa-ok vmauth-ok)))
(assert (=> found resumed))                    ; only a resumed run has a VM of its RUN_ID from before
(assert (=> found-running found))

; Where the host stage stops the run before it starts the broker: VM-111..VM-115.
(define-fun pre-stop () Bool
  (or (not sa-ok) (not region-ok) (not project-known) cred-unreadable (and vmauth-set (not vmauth-ok))))
(define-fun started () Bool (and enabled (not pre-stop)))                 ; the broker is started
(define-fun dies () Bool (or broker-dies (not token-ok) (not resume-gce-ok))) ; it exits during its start
(define-fun on () Bool (and started (not dies) (not port-late)))        ; the run went on, its container with the broker's address

; --- the situation: the one thing that happens in the run ------------------------------------------------

(declare-datatype Op ((o-none) (o-up) (o-quota) (o-status) (o-down) (o-proxy)   ; `gcp` commands
                      (o-tool-start) (o-tool-status)                             ; the agent's tools
                      (o-tick)                                                   ; a beat of the idle watch
                      (o-run-end)))                                              ; the run ends
(declare-const op Op)
(declare-const has-vm Bool)          ; the broker has the run's VM as it happens
(declare-const reachable Bool)       ; the broker answers at its address (VM-122, VM-127)

(assert (=> (not (= op o-none)) on))

; `gcp up` and `gcp quota`: what Compute Engine answers.
(declare-datatype Zones ((z-some)      ; the region has zones that are UP
                         (z-none)      ; it has none (VM-123)
                         (z-refused)   ; the list of zones is refused: every zone the region lists (VM-91)
                         (z-error)))   ; the list fails otherwise (VM-121)
(declare-const zones Zones)
(declare-const type-offered Bool)    ; some zone of the region offers the machine type (VM-124)
(declare-const quota-fails Bool)     ; Compute Engine refuses or fails a call of the quota check (VM-121)
(declare-const room Bool)            ; the quota check finds room for one more VM
; Where a `gcp up`'s tries of the zones end (VM-67..VM-70).
(declare-datatype End ((r-ok)            ; the VM runs, its host keys learnt, the broker's login taken
                       (r-capacity-all)  ; every zone is out of the machine type (VM-70)
                       (r-quota)         ; Google refuses with QUOTA_EXCEEDED (VM-65)
                       (r-sa)            ; Google refuses to attach the vmAuth account (VM-88)
                       (r-other)         ; Google refuses or fails for another reason (VM-121)
                       (r-timeout)       ; not running, stopped, or no login within VM-119's time-outs
                       (r-hostkey)))     ; the host keys not learnt, or another presented at the first login (SEC-72)
(declare-const ends End)
(declare-const skipped Bool)         ; a zone out of the machine type came before the zone the tries end in
(assert (=> (= ends r-capacity-all) skipped))
(assert (=> (= ends r-sa) vmauth-set))

; `gcp down`, `gcp proxy`.
(declare-const delete-fails Bool)    ; Compute Engine fails to delete the VM (VM-120)
(declare-const port-silent Bool)     ; the VM's port 22 does not answer within 60 s (VM-125)
(declare-const other-hostkey Bool)   ; the VM presents another host key than the broker learnt (SEC-71)

; The tools.
(declare-const starting Bool)        ; an earlier start (a `gcp up` the start tool ran) still runs
(declare-datatype Last ((l-none) (l-ok) (l-quota) (l-capacity) (l-other)))  ; how the last start ended
(declare-const last Last)
(assert (=> starting (= last l-none)))   ; a start clears what the one before it left

; The idle watch.
(declare-const connected Bool)       ; an `ssh gcp` connection is open
(declare-const probe-due Bool)       ; a minute has gone since the last probe
(declare-const login-fails Bool)     ; the probe's login fails (the VM gone, unreachable, …)
(declare-const procs Bool)           ; the agent's slice holds processes
(declare-const idle5 Bool)           ; no connection and none of the agent's processes for 5 minutes
(declare-const gone Bool)            ; Compute Engine reports the VM deleted or stopping
(assert (=> idle5 (not connected)))
; A probe that finds processes resets the 5 minutes, and a VM that is gone takes no login.
(assert (=> (and idle5 probe-due (not login-fails) (not other-hostkey)) (not procs)))
(assert (=> gone login-fails))

; The run's end, the web UI.
(declare-const hook Bool)            ; the run's exit hook ran (not the broker noticing the run's process gone)
(declare-const clicked Bool)         ; the user clicks the VM chip

; `gcp up`'s steps in the order the requirements give: SEC-69, the zones (VM-123), the machine type
; (VM-124), the quota check (VM-65, VM-108), the tries of the zones.
(define-fun up-asks () Bool (and (= op o-up) reachable))
(define-fun to-create () Bool (and up-asks (not has-vm)))
(define-fun self-refused () Bool (and to-create sa-self))
(define-fun past-self () Bool (and to-create (not sa-self)))
(define-fun no-zone () Bool (and past-self (= zones z-none)))
(define-fun zone-err () Bool (and past-self (= zones z-error)))
(define-fun zones-ok () Bool (and past-self (or (= zones z-some) (= zones z-refused))))
(define-fun no-type () Bool (and zones-ok (not type-offered)))
(define-fun checking () Bool (and zones-ok type-offered))
(define-fun q-fail () Bool (and checking quota-fails))
(define-fun q-full () Bool (and checking (not quota-fails) (not room)))
(define-fun creating () Bool (and checking (not quota-fails) room))
(define-fun created () Bool (and creating (= ends r-ok)))
(define-fun stops-in-zone () Bool
  (and creating (or (= ends r-quota) (= ends r-sa) (= ends r-other) (= ends r-timeout) (= ends r-hostkey))))

(define-fun quota-asks () Bool (and (= op o-quota) reachable))
(define-fun quota-unknown () Bool (or quota-fails (not type-offered)))  ; `gcp quota` cannot tell

(define-fun proxy-asks () Bool (and (= op o-proxy) reachable))
(define-fun relays () Bool (and proxy-asks has-vm (not port-silent)))

(define-fun probing () Bool (and (= op o-tick) has-vm (not connected) probe-due))
(define-fun login-ok () Bool (and (not login-fails) (not other-hostkey)))

(define-fun vm-op () Bool
  (or (= op o-up) (= op o-quota) (= op o-status) (= op o-down) (= op o-proxy)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome plugin (runs idle) true)                       ; the sandbox runs the plugin
(outcome startup (stops) false)                         ; the run stops with an error message at its start
(outcome broker (started none) enabled)                 ; the host stage starts the run's broker
(outcome earlier-broker (ended) false)                  ; a broker of the same run from before, before the new one starts
(outcome broker-start (exits) false)                    ; the broker exits during its start, naming the cause
(outcome start-error (holds-log) false)                 ; what the run's stop at the broker's start says
(outcome mint-with (credential-file own-identity) started)       ; what the broker's token is minted with
(outcome container-gets (address-and-secret-only) false)            ; what of the broker the container gets
(outcome agent-identity (none-of-its-own) false)        ; a Google identity of the plugin's that the agent holds
(outcome sweep (deletes) false)                         ; the orphaned VMs of this host and user
(outcome left-vm (kept deleted) (and on found))         ; a resumed run's VM from before
(outcome tools (start-status) false)                    ; the agent's MCP tools
(outcome descriptions (vm-facts) false)                 ; what the tools' descriptions say
(outcome briefing (added) false)                        ; the project's briefing in them
(outcome chip (shown none) on)                          ; the VM chip in the web UI
(outcome click (opens-console) false)                   ; what a click on the chip does

(outcome vm-exit (e0 e1 e3 e4)                          ; how the `gcp` command exits
  (and on (or (= op o-up) (= op o-quota) (= op o-status) (= op o-down)
              (and (= op o-proxy) (not relays)))))
(outcome vm-after (has none)                            ; whether the broker has the run's VM afterwards
  (and on reachable (or (= op o-up) (= op o-down))))
(outcome quota-checked (before-create) false)           ; the quota check of a `gcp up`
(outcome zone-order (up-zones-by-name all-zones-by-name) creating) ; which zones `gcp up` tries, and in which order
(outcome on-capacity (next-zone) false)                 ; a zone out of the machine type
(outcome further-zones (none) false)                    ; zones tried after a zone's other failure
(outcome hostkeys (from-guest-attributes) false)        ; where the broker learns the VM's host keys
(outcome vm-sa (none vmauth-account) created)           ; the service account the VM is created with
(outcome relay (relays none) proxy-asks)                ; whether the broker relays `ssh gcp` to the VM
(outcome agent-login (as-agent refused) false)          ; what `ssh gcp` gets on the VM
(outcome broker-login (refused) false)                  ; the broker's probe login on a VM with another host key
(outcome probe-count (some none) probing)               ; what the idle watch's probe counts
(outcome tool-start (runs-up nothing) (and on (= op o-tool-start))) ; what the start tool does
(outcome start-says (starting up no-answer) false)      ; what it says
(outcome status-says (up starting none failed no-answer) (and on (= op o-tool-status))) ; what the status tool says
(outcome status-quota (runs-vm-quota) false)            ; the status tool's look at the quota
(outcome status-advice (start-again poll start-later) false) ; what it tells the agent to do next
(outcome broker-exits (yes) false)                      ; the broker exits at the run's end
(outcome run-dir (deleted) false)                       ; the run's plugin data entries: keys, host keys and log

; --- REQUIREMENTS.md: Plugins › gcp-vm -------------------------------------------------------------------

(clause VM-01@caa66cbb8a7c enabled (plugin runs))
(clause VM-01@caa66cbb8a7c (not enabled) (plugin idle))
(not-modelled VM-99@a07c249db456 "what the image holds: no outcome of a run")

; --- REQUIREMENTS.md: Plugins › gcp-vm › VM and agent tools ----------------------------------------------

(not-modelled VM-50@8926919cdfd1 "the model's has-vm is that one VM: at most one by construction; nested virtualization a property of the VM created")
(not-modelled VM-51@241f34927556 "which settings file each setting is read from, and their defaults: the situation's variables, not an outcome")
(not-modelled VM-128@efc94ce225ca "the authentication types that are declared: a standalone fact of the manifest, no outcome of a run")
(clause VM-52@8c090c487368 on (tools start-status))
(clause VM-53@21ebb935b5cf (and on (= op o-tool-start) (not starting) reachable (not has-vm))
  (tool-start runs-up) (start-says starting))
(clause VM-109@a8681fa427d7 (and on (= op o-tool-start) starting) (tool-start nothing) (start-says starting))
(clause VM-109@a8681fa427d7 (and on (= op o-tool-start) (not starting) reachable has-vm) (tool-start nothing) (start-says up))
(clause VM-127@b4d97ad2cd30 (and on (= op o-tool-start) (not starting) (not reachable)) (tool-start nothing) (start-says no-answer))
(clause VM-127@b4d97ad2cd30 (and on (= op o-tool-status) (not starting) (not reachable)) (status-says no-answer))
(clause VM-54@89c09ba83aa2 (and on (= op o-tool-status) starting) (status-says starting))
(clause VM-54@89c09ba83aa2 (and on (= op o-tool-status) (not starting) reachable has-vm) (status-says up))
(clause VM-54@89c09ba83aa2 (and on (= op o-tool-status) (not starting) reachable (not has-vm) (or (= last l-none) (= last l-ok)))
  (status-says none))
(clause VM-54@89c09ba83aa2 (and on (= op o-tool-status) (not starting) reachable (not has-vm)
                                (or (= last l-quota) (= last l-capacity) (= last l-other)))
  (status-says failed))
(clause VM-66@ecc6a97d48d3 (and on (= op o-tool-status) (= last l-quota) reachable (not has-vm) room)
  (status-quota runs-vm-quota) (status-advice start-again))
(clause VM-66@ecc6a97d48d3 (and on (= op o-tool-status) (= last l-quota) reachable (not has-vm) (not room))
  (status-quota runs-vm-quota) (status-advice poll))
(clause VM-110@1053800351a6 (and on (= op o-tool-status) (= last l-capacity) reachable (not has-vm))
  (status-advice start-later))
(clause VM-55@bc2126991d21 (and relays (not other-hostkey)) (agent-login as-agent))
(clause VM-56@a0577d370cd2 on (descriptions vm-facts))
(clause VM-57@daf84fe01ac8 (and on briefing-set) (briefing added))

; --- REQUIREMENTS.md: Plugins › gcp-vm › Broker ----------------------------------------------------------

(clause VM-58@808c3d4fcf92 started (broker started))
(clause VM-58@808c3d4fcf92 (and started earlier) (earlier-broker ended))
(not-modelled VM-60@c4dfc2d78b0a "a command on the agent's PATH: a standalone fact, cannot conflict")
(clause VM-111@5542a672acca (and enabled (not sa-ok)) (startup stops) (broker none))
(clause VM-112@d023d1183c2e (and enabled (not region-ok)) (startup stops) (broker none))
(clause VM-113@a6de90b7e7cb (and enabled (not project-known)) (startup stops) (broker none))
(clause VM-114@f7ad7d2be44a (and enabled cred-unreadable) (startup stops) (broker none))
(clause VM-115@567f63898dfb (and enabled vmauth-set (not vmauth-ok)) (startup stops) (broker none))
(clause VM-116@b30cc3516b41 (and started (or (not token-ok) (not resume-gce-ok))) (broker-start exits))
(clause VM-117@fe0df743cec8 (and started (or dies port-late)) (startup stops) (start-error holds-log))
(clause VM-61@74b0e67469b2 created (vm-exit e0) (vm-after has))
(clause VM-118@937f2bfb7fb6 (and up-asks has-vm) (vm-exit e0) (vm-after has))
(clause VM-119@80e6b75913c6 (and creating (= ends r-timeout)) (vm-exit e1) (vm-after none))
(clause VM-62@bc326ead7297 (and quota-asks (not quota-unknown) room) (vm-exit e0))
(clause VM-62@bc326ead7297 (and quota-asks (not quota-unknown) (not room)) (vm-exit e3))
(clause VM-63@64a5b08c4c41 (and (= op o-status) reachable) (vm-exit e0))
(clause VM-64@96aff6aa5013 (and (= op o-down) reachable has-vm (not delete-fails)) (vm-exit e0) (vm-after none))
(clause VM-64@96aff6aa5013 (and (= op o-down) reachable (not has-vm)) (vm-exit e0) (vm-after none))
(clause VM-120@602fd1365bb4 (and (= op o-down) reachable has-vm delete-fails) (vm-exit e1) (vm-after has))
(clause VM-65@b3fcfb6ed74b q-full (vm-exit e3) (vm-after none))
(clause VM-65@b3fcfb6ed74b (and creating (= ends r-quota)) (vm-exit e3) (vm-after none))
(clause VM-121@4557ed4ca215 (or zone-err q-fail (and creating (= ends r-other))) (vm-exit e1) (vm-after none))
(clause VM-121@4557ed4ca215 (and quota-asks quota-unknown) (vm-exit e1))
(clause VM-122@caa6be56ea1c (and on vm-op (not reachable)) (vm-exit e1))

; --- REQUIREMENTS.md: Plugins › gcp-vm › Zones -----------------------------------------------------------

(clause VM-67@899d3d687be5 (and creating (= zones z-some)) (zone-order up-zones-by-name))
(clause VM-123@a9c9aff70806 no-zone (vm-exit e1) (vm-after none))
(clause VM-124@67c6aca4d2b4 no-type (vm-exit e1) (vm-after none))
(clause VM-68@4502999805b2 (and creating skipped) (on-capacity next-zone))
(clause VM-68@4502999805b2 (and creating (= ends r-capacity-all)) (vm-after none))
(clause VM-69@30e645c9c577 stops-in-zone (further-zones none))
(clause VM-70@b23e3c5c3b35 (and creating (= ends r-capacity-all)) (vm-exit e4))
(not-modelled VM-71@6c8ed4941dc6 "which zone the broker's calls name: no outcome of the model")

; --- REQUIREMENTS.md: Plugins › gcp-vm › Web UI ----------------------------------------------------------

(clause VM-72@2e13d9a589d1 (and on has-vm) (chip shown))
(clause VM-72@2e13d9a589d1 (and on (not has-vm)) (chip none))
(clause VM-102@aca15cb0177a (and on has-vm clicked) (click opens-console))

; --- REQUIREMENTS.md: Plugins › gcp-vm › SSH -------------------------------------------------------------

(clause VM-76@f312925eea9e relays (relay relays))
(clause VM-125@0ad048b2302c (and proxy-asks (or (not has-vm) port-silent)) (vm-exit e1) (relay none))
(not-modelled VM-77@c9c1d9f0a61a "a property of every VM created (its address and tag): cannot conflict")

; --- REQUIREMENTS.md: Plugins › gcp-vm › VM lifetime -----------------------------------------------------

(clause VM-79@9abd02e818f7 (and (= op o-tick) has-vm idle5) (vm-after none))
(clause VM-80@22a24ecfd895 (and probing login-ok procs) (probe-count some) (vm-after has))
(clause VM-80@22a24ecfd895 (and probing login-ok (not procs)) (probe-count none))
(clause VM-80@22a24ecfd895 (and probing (not login-ok)) (probe-count none))
(clause VM-126@9fad025c2985 (and probing (not login-ok) gone) (vm-after none))
(clause VM-81@326b45714442 (= op o-run-end) (broker-exits yes))
(clause VM-81@326b45714442 (and (= op o-run-end) has-vm) (vm-after none))
(not-modelled VM-82@4e50072be34f "Google's deletion after 5 hours is a property of every VM created; what the broker does once it is gone is VM-126")
(clause VM-83@ff6a03e234ec (and on orphans) (sweep deletes))
(clause VM-84@91325fc4a66e (and on found found-running keys-kept) (left-vm kept))
(clause VM-84@91325fc4a66e (and on found (not (and found-running keys-kept))) (left-vm deleted))
(not-modelled VM-85@f7b86252ff4d "a property of every VM's boot disk: cannot conflict")

; --- REQUIREMENTS.md: Plugins › gcp-vm › VM service account ----------------------------------------------

(clause VM-86@ac74368b549a (and created (not vmauth-set)) (vm-sa none))
(clause VM-87@b82d8ea2d085 (and created vmauth-set) (vm-sa vmauth-account))
(clause VM-88@ceb7dde90799 (and creating (= ends r-sa)) (vm-exit e1) (vm-after none))

; --- REQUIREMENTS.md: Plugins › gcp-vm › Setup and required permissions ----------------------------------

(not-modelled VM-89@2cfd328e5280 "a precondition in Google Cloud the user sets up once, not the sandbox's behaviour")
(not-modelled VM-90@e71b308fa7b0 "the broker's IAM permissions: a precondition in Google Cloud, not an outcome of a run")
(clause VM-91@fa991e86f509 (and creating (= zones z-refused)) (zone-order all-zones-by-name))
(not-modelled VM-92@9861d5261620 "the names of the VM and its disk: a standalone fact, cannot conflict")
(not-modelled VM-93@eff9ba8573fd "permissions the broker does without: a precondition in Google Cloud")
(not-modelled VM-94@347d51a32b3d "a permission a custom image needs: a precondition in Google Cloud")
(not-modelled VM-95@2cc112d0df3d "the default image: a setting's default, no outcome of a run")
(not-modelled VM-104@8629370d962d "what the VM image must hold: a precondition, not the sandbox's behaviour")
(not-modelled VM-96@2bdff13b86c7 "which machine types work: a precondition, not the sandbox's behaviour")
(not-modelled VM-105@407200192eb9 "an organization policy: a precondition in Google Cloud")
(not-modelled VM-106@af9e119fb569 "where the broker's log is kept (the run's plugin data); that it goes with the run's other entries is SEC-73's outcome")

; --- SECURITY.md: Plugins › gcp-vm -----------------------------------------------------------------------

(clause VM-59@7f6fce89754d (and started cred-file) (mint-with credential-file))
(clause VM-59@7f6fce89754d (and started (not cred-file)) (mint-with own-identity))
(clause VM-101@7ae8fff77696 on (container-gets address-and-secret-only))
(clause VM-107@2507ba2c550d on (agent-identity none-of-its-own))
(clause SEC-69@7b25c4fc85b4 self-refused (vm-exit e1) (vm-after none))
(clause VM-108@bf7924e3d375 checking (quota-checked before-create))
(not-modelled VM-73@cccfa430eb5a "the run's two SSH keys and where they go: a standalone fact, cannot conflict")
(not-modelled VM-74@2b7e7fe03615 "the startup script's contents: a property of every VM created")
(not-modelled VM-75@f90a5f02d26a "a metadata value of every VM created: cannot conflict")
(clause SEC-70@2e2a690a1cc9 created (hostkeys from-guest-attributes))
(clause SEC-71@3b07f7f4c9cc (and relays other-hostkey) (agent-login refused))
(clause SEC-71@3b07f7f4c9cc (and probing other-hostkey) (broker-login refused))
(clause SEC-72@fe844a4ceae2 (and creating (= ends r-hostkey)) (vm-exit e1) (vm-after none))
(clause SEC-73@79cd34ce37cb (and (= op o-run-end) hook) (run-dir deleted))
