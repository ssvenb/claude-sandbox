; The part of the model `web-access` of before step 6.1 that is `plugins/vs-code`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Web UI › VS Code"
  "SECURITY.md: Web UI › VS Code")
(declare-datatype Ev ((e-request) (e-click) (e-leave) (e-delete) (e-vsc-start)))
(declare-const ev Ev)
(declare-const built Bool)        ; web/dist holds the built pages
(declare-datatype Path ((p-server) (p-other)))   ; under /plugins/vs-code/, the rest
(declare-const path Path)
; What the server finds for a request for a run's page server of a plugin (an editor's): that answers; the project's view has
; not declared it within 20 s; no run named, the plugin not enabled, or its server exits before it
; listens. That the run has no running session is `session-runs`' to say.
(declare-datatype Vsc ((v-ok) (v-late) (v-bad)))
(declare-const vsc Vsc)

; The page server.
(declare-const session-runs Bool) ; the session runs (a click); a session of the run runs (a request, a server's start)
(declare-const booting Bool)      ; it runs, and its agent is not ready yet: its run still boots
(declare-const vsc-error Bool)    ; the run's page server answers the page's first request with an error
(declare-const tab-open Bool)     ; the page opened a tab of its for the run
(declare-const server-up Bool)    ; the web UI server runs as the run's last session is deleted
(declare-const stale Bool)        ; the image it runs in is not up to date
(define-fun vsc-start () Bool (= ev e-vsc-start))

(assert (=> booting session-runs))
(assert (=> (= ev e-click) (and session-runs (not booting))))   ; no button to click of an ended session (WEB-328), nor of one that boots (WEB-334)
(assert (=> vsc-start session-runs))        ; WEB-110's trigger; SBX-16 refuses its container otherwise
(assert (=> (= vsc v-ok) session-runs))     ; its container went with the session (SBX-14)
(declare-const passes Bool)   ; the web UI server lets the request through: its Host and Origin
; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome answer (its-server r502 r503) (and passes (= path p-server))) ; the web UI server's answer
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

; --- SECURITY.md: Web UI › VS Code -----------------------------------------------------------------------

(clause WEB-114@fa4e103442ec vsc-start (vsc-trust restricted))
(clause SEC-131@860391321b2b vsc-start (vsc-host unreachable))

; What holds in each situation of this part.
(assert (=> passes (= ev e-request)))
