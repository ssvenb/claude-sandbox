; The security model's model (SPEC-46): SECURITY.md's Security model, the principles the sandbox's
; security rests on, checked together with area-level requirements that apply them, so that an area
; requirement that parts from a principle (a limit inside the container taken as a boundary, a long-lived
; key handed to the container, code the container wrote run on the host) makes the check fail.
; FORMAL_MODEL.md says how it is read.
;
; A situation is one run, seen through seven independent facets: one limit on what the agent can do
; (where it is enforced), one credential (what kind it is), one piece of code the host might run (where it
; comes from, and which process would run it), one thing that comes out of the container, one git
; operation the web UI asks of the run, the agent's home copy, and data-mounts. Each facet is a variable of
; its own, so every combination is a situation. "Stop the run with an error message" is a stop: the run's
; container does not start.
;
; An area requirement that only restates a principle for its own area is a redundancy to the check; it is
; waived with that reason, and kept so that the check fails as soon as the two texts part.

(sections
  "SECURITY.md: Security model")

; --- the situation: a limit on the agent ----------------------------------------------------------------

; Each limit with the place it is enforced: inside the container (the branch guard and what it checks,
; the root-owned read-only files of SEC-05, sudo withheld by the permissions plugin's grants, a role's
; briefing's rules), on the host (the credential proxy's route rules, the Docker broker's checks) or
; outside the sandbox (the forge's branch protection, what a token may do).
(declare-datatype Limit ((l-none) (l-branch-guard) (l-allowed-paths) (l-denied-paths) (l-read-only-opt)
                         (l-sudo) (l-briefing) (l-proxy-rules) (l-broker-checks)
                         (l-forge-protection) (l-token-scope)))
(declare-const limit Limit)
(declare-const guard-set Bool)       ; the project group sets git-workspace's `branchGuard`
(declare-const guard-value Bool)     ; … to true
(declare-const docker Bool)          ; virtualization's `docker` is on (VIRT-04)

(define-fun guard-on () Bool (ite guard-set guard-value true))   ; on by default (SEC-04)
(define-fun in-container () Bool
  (or (= limit l-branch-guard) (= limit l-allowed-paths) (= limit l-denied-paths)
      (= limit l-read-only-opt) (= limit l-sudo) (= limit l-briefing)))
(define-fun on-host () Bool (or (= limit l-proxy-rules) (= limit l-broker-checks)))
(define-fun outside () Bool (or (= limit l-forge-protection) (= limit l-token-scope)))
; Only the branch guard checks a role's allowed and denied files (SEC-25, SEC-31), so they are there only with it.
(assert (=> (or (= limit l-branch-guard) (= limit l-allowed-paths) (= limit l-denied-paths)) guard-on))

; --- the situation: a credential -------------------------------------------------------------------------

; A run's token (token-auth's github-app or gcp-service-account token), a token of a configuration
; without a role (`hostTokens`), the setup key the host mints with a netbird-pat (NB-03), the agent's SSH
; key to a VM and the broker's own (VM-73), and the long-lived keys SEC-09 names: the GitHub App's private
; key, a service account's credentials, a route's credential and deepseek's API key (the proxies' keys),
; Claude's and Copilot's logins, the user's MCP servers' OAuth tokens, a NetBird PAT and a setup key the
; user made, an AnyConnect username and password. The AnyConnect session cookie of the host's login (AC-08),
; which the server may keep valid beyond 24 hours: SEC-10's one deliberate exception (SEC-79). And any other: one handed to the container that stops working within 24 hours, and a key
; that does not, which no area requirement names yet (the principles alone speak of them).
(declare-datatype Cred ((k-none) (k-run-token) (k-host-token) (k-nb-minted) (k-vm-agent-key)
                        (k-vm-broker-key) (k-app-key) (k-sa-cred) (k-route-cred) (k-deepseek-key)
                        (k-claude-login) (k-copilot-login) (k-mcp-oauth) (k-nb-pat) (k-nb-user-key)
                        (k-ac-login) (k-ac-cookie) (k-other-short) (k-other-key)))
(declare-const cred Cred)

; Short-lived: stops working on its own within 24 hours or after its single use (SEC-10): a token (1 hour),
; the minted setup key (single-use, keyExpiry at most 86400 s), the agent's key to a VM Google deletes
; within 5 hours (VM-82). The broker's key lives as long as the run.
(define-fun short-lived () Bool
  (or (= cred k-run-token) (= cred k-host-token) (= cred k-nb-minted) (= cred k-vm-agent-key)
      (= cred k-other-short)))
(define-fun for-container () Bool
  (or (= cred k-run-token) (= cred k-nb-minted) (= cred k-vm-agent-key) (= cred k-other-short)
      (= cred k-ac-cookie)))
(define-fun exception () Bool (= cred k-ac-cookie))   ; handed over though not short-lived (SEC-79)
(define-fun long-lived () Bool
  (or (= cred k-app-key) (= cred k-sa-cred) (= cred k-route-cred) (= cred k-deepseek-key)
      (= cred k-claude-login) (= cred k-copilot-login) (= cred k-mcp-oauth) (= cred k-nb-pat)
      (= cred k-nb-user-key) (= cred k-ac-login)))
(define-fun nb-user-key () Bool (= cred k-nb-user-key))   ; a NetBird service's `auth` names a netbird-setup-key

; --- the situation: code the host might run ---------------------------------------------------------------

; A plugin's or agent's host code (`plugin.py`, `agent.py`) of the checkout the sandbox runs from; code in a
; place an environment variable names; what the container wrote or names (a file of the mirror, of the
; home copy or of /data; a hook a repository's `.git/config` names); a provider a project's route names
; (SEC-38). Who would run it: a run's host stage, or the polling service for a source or action call.
(declare-datatype Code ((x-none) (x-checkout) (x-env-named) (x-container-written) (x-route-provider)))
(declare-const code Code)
(declare-datatype Caller ((c-run-stage) (c-poll-call)))
(declare-const caller Caller)

; --- the situation: what comes out of the container --------------------------------------------------------

; The files it writes where the host sees them (the mirror, the home copy, /data), its output (a `docker
; exec`'s), a request on a socket it is given (the credential proxy, the delegation service, the gcp-vm
; broker).
(declare-datatype Out ((o-none) (o-files) (o-output) (o-request)))
(declare-const out Out)

; --- the situation: a git operation the web UI asks of a run ---------------------------------------------

; The list of the run's changes, or the diff of one path: among the run's changed files, or not.
(declare-datatype Git ((g-none) (g-list) (g-diff-listed) (g-diff-unlisted)))
(declare-const git Git)

; --- the situation: the agent's home ------------------------------------------------------------------------

(declare-datatype HomeAgent ((a-claude) (a-copilot) (a-other)))   ; the run's agent: claude, copilot, another
(declare-const agent HomeAgent)
(declare-const home-on Bool)          ; the agent's `homeMount` is true (default)
(declare-const home-dir Bool)         ; its `homeDir` is a directory
(assert (=> (= agent a-other) (not home-on)))   ; only claude and copilot have a `homeMount`
(define-fun home-agent () Bool (not (= agent a-other)))

; --- the situation: data-mounts --------------------------------------------------------------------------------

(declare-const dm Bool)               ; data-mounts is switched on
(declare-const read-only Bool)        ; its `readOnly` is true
(declare-const name-bad Bool)         ; the project's name is empty, `.` or `..`, or holds a `/` or a NUL (DM-04)
(define-fun data-up () Bool (and dm (not name-bad)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------------

(outcome startup (stops) false)                                ; the run stops with an error message at its start
(outcome agent-root (reachable) false)                         ; whether the agent can be root in the container

(outcome enforcement (guardrail boundary) (or in-container on-host)) ; what the limit is
(outcome relied-on (yes no) (not (= limit l-none)))            ; whether the sandbox's security rests on it
(outcome pre-push (installed) false)                           ; git-workspace's branch guard hook
(outcome no-verify (skips) false)                              ; `git push --no-verify` and the limit
(outcome checked-by (branch-guard-only) false)                 ; what checks a role's allowed or denied files
(outcome opt-files (root-read-only) false)                     ; managed settings, /opt/plugins, /opt/agents
(outcome agent-version (pinned-at-build) false)                ; the agent CLI's version
(outcome self-update (disabled) false)                         ; the agent CLI's own update

(outcome in-container (credentials-file no) (not (= cred k-none))) ; whether and how the credential enters the container
(outcome kept-in (host-process) false)                         ; where a credential the container does not get is kept
(outcome cred-dir (user-only) false)                           ; the host directory the run's tokens are in

(outcome host-runs (yes never) (not (= code x-none)))          ; whether the host runs the code
(outcome process (run-host-stage apart-per-plugin) false)      ; the host process that runs it (run-host-stage: the run's job, SBX-01; apart-per-plugin: a catalog's or action's own job, a source's job worker, POLL-10)
(outcome taken-as (hostile-input) (not (= out o-none)))        ; how the host takes what comes out of the container
(outcome git-in (container nowhere) (not (= git g-none)))      ; where the git operation runs
(outcome proxy-sockets (read-only) false)                      ; how the credential proxy's sockets are mounted
(outcome demo-route-socket (unmounted) false)                  ; a demo-only route's socket directory, in a sandbox

(outcome home (per-run-copy none) (and home-agent (or (not home-on) home-dir))) ; the agent's home in the container
(outcome home-credentials (left-out) false)                    ; the credentials of the user's home
(outcome copied-back (nothing) false)                          ; what of the copy reaches the user's home

(outcome data (project-dir-only none) (or (not dm) data-up))   ; what of the data directory the container gets
(outcome data-mode (read-only read-write-as-user) data-up)     ; what the agent may do to /data

; --- SECURITY.md: Security model ------------------------------------------------------------------------------

; The container/host boundary and guardrails.
(clause SEC-01@a2f195929473 on-host (enforcement boundary) (relied-on yes))
(clause SEC-01@a2f195929473 in-container (enforcement guardrail))
(clause SEC-02@fae4f340bdfa true (agent-root reachable))
(clause SEC-03@a678119cfeb7 in-container (relied-on no))
(clause SEC-04@b271240c079a guard-on (pre-push installed))
(clause SEC-21@e4dfef963b77 (= limit l-branch-guard) (no-verify skips))
(clause SEC-25@8a22f981cb5a (= limit l-allowed-paths) (checked-by branch-guard-only) (no-verify skips))
(clause SEC-31@01a6f9f49983 (= limit l-denied-paths) (checked-by branch-guard-only) (no-verify skips))
(clause SEC-05@a289f0847f4c true (opt-files root-read-only))
(clause SEC-06@fa5911d8283c outside (relied-on yes))
(clause SEC-06@fa5911d8283c (= limit l-branch-guard) (relied-on no))
(clause SEC-07@2219aa873937 true (agent-version pinned-at-build))
(clause SEC-22@e953145daa9d true (self-update disabled))

; What comes out of the container, and what the host runs.
(clause SEC-08@f570ab3bb943 (not (= out o-none)) (taken-as hostile-input))
(clause SEC-11@9dfc1afafab6 (= code x-container-written) (host-runs never))
(clause SEC-12@2944182338cb (= git g-list) (git-in container))
(clause SEC-26@472516d77a51 (= git g-diff-listed) (git-in container))
(clause SEC-27@16a8fc3acbe9 (= git g-diff-unlisted) (git-in nowhere))
(clause SEC-28@1452767727b4 (= code x-checkout) (host-runs yes))
(clause SEC-28@1452767727b4 (or (= code x-env-named) (= code x-route-provider)) (host-runs never))
(clause SEC-29@f539a7cd7c90 (and (= code x-checkout) (= caller c-run-stage)) (process run-host-stage))
(clause SEC-30@e72c50c78e70 (and (= code x-checkout) (= caller c-poll-call)) (process apart-per-plugin))

; Credentials.
(clause SEC-09@3643235ff0d0 long-lived (in-container no))
(clause SEC-10@ddc2d8bdbefd for-container (in-container credentials-file))
(clause SEC-10@ddc2d8bdbefd (and (not short-lived) (not exception) (not (= cred k-none))) (in-container no))
(clause SEC-23@c167bdb4fc88 (and (not short-lived) (not exception) (not (= cred k-none))) (kept-in host-process))

; The agent's home copy.
(clause SEC-13@1f192b6db1ce (and home-agent home-on) (home per-run-copy) (home-credentials left-out))
(clause SEC-24@868194fbdb4b (and home-agent home-on) (copied-back nothing))

; Sockets and the host.
(clause SEC-15@2313890be7b0 true (proxy-sockets read-only))
(clause SEC-16@cf5048c658ec true (demo-route-socket unmounted))
(not-modelled SEC-17@e685e1a247f1 "a requirement on the host's set-up (the user's groups), no outcome of a run; INST-13 and INST-14 are the installer's model's")

; data-mounts.
(clause SEC-18@f9667d81736d data-up (data project-dir-only))
(clause SEC-18@f9667d81736d (and data-up read-only) (data-mode read-only))
(clause DM-04@14145730fced (and dm name-bad) (startup stops))
(clause SEC-19@d6bbd422e422 (not dm) (data none))
(not-modelled SEC-20@8f9bda4d4ef4 "what the documentation says of data-mounts: a standalone fact, cannot conflict")

; --- area-level requirements that apply the principles ------------------------------------------------------

; Guardrails inside the container (SEC-01, SEC-03).
(clause VIRT-04@38257186c5d3 (and docker in-container) (relied-on no))
(clause PERM-10@82f84bd3d215 (= limit l-sudo) (relied-on no))

; Credentials (SEC-09, SEC-10).
(clause TOK-18@e7a55a21bf38 (= cred k-run-token) (in-container credentials-file) (cred-dir user-only))
(clause GH-22@f0a5465484bf (= cred k-host-token) (in-container no))
(clause NB-06@0dbbb6a0a889 nb-user-key (startup stops) (in-container no))
(clause NB-14@bee802236226 (= cred k-nb-minted) (in-container credentials-file))
(clause SEC-79@b39b6b89c267 exception (in-container credentials-file))
(clause VM-73@cccfa430eb5a (= cred k-vm-agent-key) (in-container credentials-file))
(clause VM-73@cccfa430eb5a (= cred k-vm-broker-key) (in-container no))

; Code the host runs (SEC-28).
(clause SEC-38@18da1c48bf80 (= code x-route-provider) (startup stops) (host-runs never))

; The agent's home (SEC-13).
(clause SET-07@a59f1fa95e8c (and (= agent a-claude) home-on home-dir) (home per-run-copy) (home-credentials left-out))
(clause SET-07@a59f1fa95e8c (and (= agent a-claude) (not home-on)) (home none))
(clause SET-11@402652e29ecc (and (= agent a-copilot) home-on home-dir) (home per-run-copy) (home-credentials left-out))
(clause SET-11@402652e29ecc (and (= agent a-copilot) (not home-on)) (home none))

; data-mounts (SEC-18).
(clause DM-03@5451e1973243 (and data-up (not read-only)) (data-mode read-write-as-user))

; --- waivers: area requirements that restate a principle for their area ------------------------------------

(waive redundancy SEC-06@fa5911d8283c "its branch guard clause is SEC-03 for the branch guard; kept so that SEC-06 and SEC-03 cannot part")
(waive redundancy SEC-09@3643235ff0d0 "SEC-10's 'only' keeps every credential that is not short-lived out; SEC-09 names the long-lived ones, kept so that a key named there cannot be made short-lived by the model alone")
(waive redundancy VIRT-04@38257186c5d3 "SEC-03 for a run with Docker on, in virtualization's own section; kept so the two cannot part")
(waive redundancy PERM-10@82f84bd3d215 "SEC-03 for the permissions plugin's grants, in its own section; kept so the two cannot part")
(waive redundancy NB-14@bee802236226 "SEC-10 for the vpn plugin's minted NetBird setup key, in its own section; kept so the two cannot part")
(waive redundancy SEC-79@b39b6b89c267 "SEC-10 names its own exception; SEC-79 states it in the vpn plugin's section, kept so the two cannot part")
(waive redundancy VM-73@cccfa430eb5a "SEC-10 for the gcp-vm plugin's two SSH keys, in its own section; kept so the two cannot part")
(waive redundancy SET-07@a59f1fa95e8c "where homeMount is on, SEC-13 for claude's home, in the settings' own section; kept so the two cannot part")
(waive redundancy SET-11@402652e29ecc "where homeMount is on, SEC-13 for copilot's home, in the settings' own section; kept so the two cannot part")
