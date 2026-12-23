; The dev-server plugin's model (SPEC-43): one session of a project's run, as a driver (the web UI,
; run.sh, the orchestrator's delegation service) asks the sandbox to start or resume it, the branch's
; demo lock the sandbox gives or refuses it, the dev-server plugin's host stage, the server in the
; sandbox, and, for a run with a demo, its demo container and at most one thing that happens to it: a
; file changes, its server is not running, a demoSetup command fails, or the run ends. FORMAL_MODEL.md
; says how it is read.
;
; A situation is what the run's configuration gives the plugin (whether it is enabled, its `command`,
; `run`, `port`, `demoSetup`, `ignore` and `agentHome`), the run's role's `demo`, the branch the session is
; started on and who holds that branch's demo lock, the driver that asks, what the host is like (where
; the web UI listens, demo containers other runs left behind), and the one event. "Refuse the run" is
; a stop: the run's container does not start. A refused session (DEV-83) starts nothing at all.

(sections
  "REQUIREMENTS.md: Plugins › dev-server"
  "REQUIREMENTS.md: Plugins › dev-server › In the sandbox"
  "REQUIREMENTS.md: Plugins › dev-server › The demo container"
  "REQUIREMENTS.md: Plugins › dev-server › Which roles get a demo"
  "REQUIREMENTS.md: Plugins › dev-server › One demo per branch"
  "REQUIREMENTS.md: Plugins › dev-server › Host access"
  "SECURITY.md: Plugins › dev-server")

; --- the situation: the configuration --------------------------------------------------------------------

(declare-const enabled Bool)       ; the run's configuration switches the plugin on
(declare-const command-set Bool)   ; .plugins["dev-server"].command is set and not empty
(declare-datatype Switch ((sw-unset) (sw-true) (sw-false) (sw-bad)))   ; a boolean setting: unset, true, false, anything else
(declare-const run-setting Switch)      ; `run` (default true)
(declare-const home-setting Switch)     ; `agentHome` (default false)
(declare-datatype Port ((p-unset) (p-ok) (p-bad)))   ; `port`: unset, a whole number 1..65535, anything else (null included)
(declare-const port Port)
(declare-datatype Setup ((ds-unset) (ds-ok) (ds-bad)))   ; `demoSetup`: unset, a list of strings, anything else
(declare-const demo-setup Setup)
(declare-datatype Ignore ((ig-unset) (ig-ok) (ig-bad)))   ; `ignore`: unset or an empty list, a list of name patterns, anything else (an entry empty or with a `/` included)
(declare-const ignore Ignore)
(declare-datatype RoleDemo ((rd-on) (rd-off) (rd-bad)))  ; the role's `demo`: true; false, unset or no role; anything else
(declare-const role-demo RoleDemo)

; --- the situation: the session's start --------------------------------------------------------------------

(declare-const existing Bool)      ; started or resumed on an existing branch (DEV-81), not on a branch of its own (DEV-82)
(declare-datatype Holder ((ho-none)       ; no session holds the branch's demo lock
                          (ho-running)    ; another running session holds it
                          (ho-gone)))     ; the session that held it no longer runs: ended, or its container gone (DEV-91)
(declare-const holder Holder)
(declare-datatype Driver ((dr-web) (dr-runsh) (dr-orch)))   ; who asked for the start or the resume
(declare-const driver Driver)
(declare-datatype Launch ((l-terminal) (l-web) (l-oauth)))  ; started from a terminal, the web UI, the web UI behind serve-oauth.py
(declare-const launch Launch)
(declare-const dm-on Bool)         ; the data-mounts plugin is enabled for the run (DEV-103)
(declare-const leftovers Bool)     ; demo containers exist whose run's own container is not running (DEV-92)

; A branch of its own is not known before the session runs: nobody else can be on it (DEV-82).
(assert (=> (not existing) (= holder ho-none)))

; --- the situation: one event in the run -------------------------------------------------------------------

(declare-datatype Event ((e-none)
                         (e-change)          ; a file under the demo container's /workspace changes, none of the three below
                         (e-change-ignored)  ; … under a directory named .git, node_modules, .venv, __pycache__ or dist
                         (e-change-named)    ; … whose name, or a directory's it is under, matches an entry of `ignore` (DEV-106)
                         (e-change-git)      ; … that git's ignore rules match (DEV-107)
                         (e-dead)            ; the demo server is not running
                         (e-setup-fails)     ; a demoSetup command fails
                         (e-end)))           ; the run's container is gone
(declare-const ev Event)
(declare-const git-fails Bool)     ; git cannot say which files it ignores in the demo container's checkout (DEV-108)

; --- what follows from it ------------------------------------------------------------------------------------

(define-fun run-off () Bool (= run-setting sw-false))
; A session with a demo (DEV-74), as the sandbox works it out before the session starts: the role's
; `demo`, and the plugin's command and port set and run not false.
(define-fun wants-demo () Bool
  (and enabled (= role-demo rd-on) command-set (not (= port p-unset)) (not run-off)))
(define-fun taken () Bool (and existing (= holder ho-running)))          ; the lock is another's (DEV-83)
(define-fun refused () Bool (and wants-demo taken))                      ; the session is refused (DEV-83)
; The host stage refuses the run: DEV-94, DEV-95, DEV-97, DEV-98, DEV-105 for the plugin's settings, DEV-76 for the role's `demo`.
(define-fun bad-settings () Bool
  (and enabled (or (= run-setting sw-bad) (= home-setting sw-bad) (= port p-bad) (= demo-setup ds-bad) (= ignore ig-bad))))
(define-fun stops () Bool (and (not refused) (or bad-settings (= role-demo rd-bad))))
(define-fun on () Bool (and enabled (not refused) (not stops)))         ; the plugin's host stage went on, the container starts
(define-fun serves () Bool (and on command-set (not run-off)))           ; the server runs in the sandbox (DEV-51)
(define-fun demo () Bool (and on wants-demo))                            ; the run has a demo container (DEV-74)
(define-fun holds () Bool (and wants-demo (not taken)))                  ; the session holds the branch's demo lock

(assert (=> (not (= ev e-none)) demo))   ; the events are the demo container's
(assert (=> (= ev e-setup-fails) (= demo-setup ds-ok)))
(assert (=> (= ev e-change-named) (= ignore ig-ok)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) ----------------------------------------------------------

(outcome session (started refused) true)             ; the sandbox starts the session, or refuses it before anything starts
(outcome listed (no) false)                          ; whether a refused session is added to the session list
(outcome lock (held none) true)                      ; whether the session holds the branch's demo lock
(outcome refusal-error (names-holder) false)         ; what a refusal's error says
(outcome refusal-shown (where-asked printed-exit-1 tool-answer) false) ; where the driver shows the refusal
(outcome startup (stops) false)                      ; the host stage refuses the run with an error message
(outcome sandbox-server (runs none) on)              ; the project's server in the sandbox
(outcome mcp-tools (given none) on)                  ; the agent's dev-server MCP tools
(outcome sandbox-ports (none) false)                 ; what the sandbox publishes
(outcome demo-container (started none) on)           ; the demo container sandbox-demo-<RUN_ID>
(outcome demo-from (same-image-and-mirror) false)    ; the demo container's image and /workspace
(outcome demo-command (sandbox-command) false)       ; what the demo container runs
(outcome demo-setup-run (before-server) false)       ; when the demoSetup commands run
(outcome setup-failure (warn-go-on) false)           ; what a failed demoSetup command does
(outcome on-change (restart keep) false)             ; what a changed file does to the demo server
(outcome when-dead (retry-10s) false)                ; what a demo server that is not running gets
(outcome bind (web-bind loopback) demo)              ; the address the demo's port is published on
(outcome link (shown) false)                         ; the demo's button and tag
(outcome demo-gets (siblings) false)                 ; what the demo container is given of the sibling plugins'
(outcome agent-home (mounted) false)
(outcome demo-data (read-only) false)                ; the project's data directory at /data in the demo container                 ; the agent's home in the demo container
(outcome demo-secrets (none) false)                  ; Claude's login route, the App key, the host's Docker socket
(outcome agent-code (demo-only) false)               ; where the agent's code runs
(outcome at-end (removed) false)                     ; the demo container and its link once the run's container is gone
(outcome lock-at-end (freed-after-removal) false)    ; the branch's lock once the session ends
(outcome sweep (removed) false)                      ; leftover demo containers as a session with a demo starts

; --- REQUIREMENTS.md: Plugins › dev-server -------------------------------------------------------------------

(not-modelled DEV-01@8db037f5bab4 "availability for every agent: no requiredAgent, PLG-05 and PLG-08 in the configuration's model")
(clause DEV-02@654ad416d121 (and on (not command-set)) (sandbox-server none) (demo-container none) (mcp-tools none))
(clause DEV-93@31195db82fc8 (and on run-off) (sandbox-server none) (demo-container none) (mcp-tools none))
(clause DEV-94@6bf8d203f945 (and enabled (not refused) (= run-setting sw-bad)) (startup stops))
(clause DEV-97@e75c355770f0 (and enabled (not refused) (= port p-bad)) (startup stops))
(clause DEV-98@edc481428822 (and enabled (not refused) (= demo-setup ds-bad)) (startup stops))
(not-modelled DEV-101@6e4a56aea432 "the web UI server's save of the project, no outcome of a session's run (as DEV-94's and DEV-95's refusal to save)")
(clause DEV-105@d8d04381300d (and enabled (not refused) (= ignore ig-bad)) (startup stops))

; --- In the sandbox ---------------------------------------------------------------------------------------------

(clause DEV-50@dfe7698386f5 true (sandbox-ports none))
(clause DEV-51@7c8333f6f244 serves (sandbox-server runs))
(clause DEV-52@13392d8a0241 serves (mcp-tools given))
(not-modelled DEV-53@9df54280712c "a command in the image, a standalone fact: no outcome of a run")

; --- The demo container -----------------------------------------------------------------------------------------

(clause DEV-54@b0fc83304e31 demo (demo-from same-image-and-mirror))
(clause DEV-55@49178d86d55a (and demo (= demo-setup ds-ok)) (demo-setup-run before-server))
(clause DEV-99@28416e208b08 (= ev e-setup-fails) (setup-failure warn-go-on))
(clause DEV-56@5d2698d2e81d demo (demo-command sandbox-command))
(clause DEV-57@7b47b92ce638 (= ev e-change) (on-change restart))
(clause DEV-57@7b47b92ce638 (= ev e-change-ignored) (on-change keep))
(clause DEV-106@b002ee3d80a8 (= ev e-change-named) (on-change keep))
(clause DEV-107@edbb5e12ed79 (and (= ev e-change-git) (not git-fails)) (on-change keep))
(clause DEV-108@2c4dcc402497 (and git-fails (or (= ev e-change) (= ev e-change-git))) (on-change restart))
(clause DEV-58@3281b9ede041 (= ev e-dead) (when-dead retry-10s))
(clause DEV-59@ab1dbb915e00 (and demo (= launch l-web)) (bind web-bind))
(clause DEV-59@ab1dbb915e00 (and demo (not (= launch l-web))) (bind loopback))
(clause DEV-60@f15e529ce4a8 demo (link shown))
(clause DEV-61@95616144d7d7 (= ev e-end) (at-end removed))
(not-modelled DEV-62@0ca228d8d4ee "where the demo's output goes, a standalone fact")
(not-modelled DEV-63@069e4628e5fe "what the project's command must do to be reachable: a demand on the project, not the sandbox's behaviour")
(clause DEV-64@cef0ac610c81 demo (agent-code demo-only))
(clause DEV-65@a8d4f5c21bbe demo (demo-gets siblings))
(clause DEV-66@1ede15c151ef (and demo (= home-setting sw-true)) (agent-home mounted))
(clause DEV-95@dc3d515bcf69 (and enabled (not refused) (= home-setting sw-bad)) (startup stops))
(clause DEV-103@0e15fddd21a7 (and demo dm-on) (demo-data read-only))
(not-modelled DEV-72@2e10db56b06f "nothing is taken back from the demo's copy of the home: a standalone property of the copy, no outcome of a run")

; --- Which roles get a demo -------------------------------------------------------------------------------------

(clause DEV-74@e742ec12b191 demo (demo-container started))
(clause DEV-75@83818f58ab2f (and on (not (= role-demo rd-on))) (demo-container none))
(clause DEV-100@ad154db9c912 (and on (= port p-unset)) (demo-container none))
(clause DEV-76@818b0fe37bbf (and (= role-demo rd-bad) (not refused)) (startup stops))
(not-modelled DEV-77@5f0dc29bf238 "which settings decide: the situation's settings are those at the resume, and DEV-74, DEV-75, DEV-100 decide by them")
(not-modelled DEV-78@2e50edb360a6 "a fact of the example coding role's file")
(not-modelled DEV-79@a9cd724b399b "a fact of the example roles' files")
(not-modelled DEV-96@d33b44bb2696 "a fact of the example quality-engineer role's file")
(not-modelled DEV-102@f53e934a6edb "a fact of the example researcher role's file")
(not-modelled DEV-104@2b80190daa66 "a fact of the example PoC-engineer role's file")

; --- One demo per branch ----------------------------------------------------------------------------------------

(not-modelled DEV-80@2886f35b652a "the invariant DEV-81, DEV-82 and DEV-83 keep: the one session's outcomes are theirs")
(clause DEV-81@5a8737ec1c95 (and wants-demo existing (not taken)) (session started) (lock held))
(clause DEV-82@5d9aa23f13e2 (and wants-demo (not existing)) (session started) (lock held))
(clause DEV-83@cd8367ef00db refused (session refused) (lock none) (listed no))
(clause DEV-84@89516b052316 refused (refusal-error names-holder))
(clause DEV-85@a068c6f91b97 (and refused (= driver dr-web)) (refusal-shown where-asked))
(clause DEV-86@9d4e6c45caed (and refused (= driver dr-runsh)) (refusal-shown printed-exit-1))
(clause DEV-87@f495f7ba6472 (and refused (= driver dr-orch)) (refusal-shown tool-answer))
(not-modelled DEV-88@b0ea3d73675a "a race of two starts: the one session of a situation that loses it finds the lock held, DEV-83's case")
(clause DEV-89@feff34df1b6d (not wants-demo) (session started) (lock none))
(clause DEV-90@2e2fc4ffe452 (and holds (= ev e-end)) (lock-at-end freed-after-removal))
(not-modelled DEV-91@0c6060e09b87 "what DEV-83's 'another running session holds' means: the situation's holder, ho-gone being free")
(clause DEV-92@71efc4dfd02d (and demo leftovers) (sweep removed))

; --- Host access ----------------------------------------------------------------------------------------------

(not-modelled DEV-69@d100c28025fe "a property of Docker Engine on Linux, no outcome of a run")

; --- SECURITY.md: Plugins › dev-server ------------------------------------------------------------------------

(clause DEV-67@a0ada30eb499 demo (demo-secrets none))
(not-modelled DEV-68@d5b84f3035d4 "a property of the containers' network, no outcome of the plugin's run")
(not-modelled DEV-73@5b4909bc6857 "a property of the containers' network, no outcome of the plugin's run")
