; The workspace plugins' model (SPEC-44): one run of the sandbox with the git-workspace, vs-code and
; project-setup plugins, each enabled or not, as the run provisions /workspace and the run's branch,
; builds the project's tools into the image and runs its setup commands at boot, and, where the branch
; guard is on, one push the agent tries. FORMAL_MODEL.md says how it is read.
;
; A situation is what the run's configuration gives the plugins (the project's repo, the run's branch
; `RUN_BRANCH` the sandbox hands it (SET-80: `run.sh --branch`'s, else the run's own), `run.sh --base`,
; `baseBranch`, the run's target branch, `branchGuard`, the group's `BRANCH_PREFIX` and commit identity, the run's push paths and denied push paths; project-setup's `.node`, `.tools`, `.apt`,
; `.npm`, `.pip` and `.setup`), what origin has, whether the run is resumed, how the image build and the
; setup commands go, and one push. "Stop the run with an error message" is a stop: the agent does not
; start on the workspace.

(sections
  "REQUIREMENTS.md: Plugins › git-workspace"
  "REQUIREMENTS.md: Plugins › vs-code"
  "REQUIREMENTS.md: Plugins › project-setup")

; --- the situation: git-workspace ------------------------------------------------------------------------

(declare-const gw Bool)                ; the run's configuration runs git-workspace
(declare-const repo Bool)              ; the project has a repo
(declare-const run-branch Bool)        ; `run.sh --branch` named the run's branch (RUN_BRANCH); else it is the run's own
(declare-const resumed Bool)           ; the run is resumed
(declare-const rb-there Bool)          ; origin has a branch of RUN_BRANCH's name
(declare-const rb-default Bool)        ; … and that branch is origin's default branch (GW-42)
(declare-const commits Bool)           ; the empty repo of a project with no repo has commits already (a resumed run's)
(declare-const base-set Bool)          ; the project sets `baseBranch`
(declare-const run-base Bool)          ; the run is given a base branch of its own (`run.sh --base`, GW-40)
(declare-const target-placeholder Bool) ; the run's target branch names {branch} (SET-16)
(declare-const cut-there Bool)         ; origin has the branch the run's own branch is to be cut from
(declare-const group-prefix Bool)      ; the project group sets `branchPrefix` (BRANCH_PREFIX, SET-23)
(declare-const group-name Bool)        ; the project group sets `userName` (userEmail alike)

; A new run's own branch names its fresh RUN_ID: origin cannot have it yet.
(assert (=> (and (not run-branch) (not resumed)) (not rb-there)))
(assert (=> (not resumed) (not commits)))
(assert (=> repo (not commits)))

; The branch guard and one push.
(declare-const guard Bool)             ; `branchGuard` is on (default on)
(declare-const push Bool)              ; the agent pushes, without --no-verify
(declare-const other-ref Bool)         ; … a ref other than the run's branch
(declare-const has-paths Bool)         ; the run has push paths (PUSH_PATHS)
(declare-const outside Bool)           ; … and the push changes a path matching none of them
(declare-const has-denied Bool)        ; the run has denied push paths (PUSH_DENIED_PATHS)
(declare-const denied-hit Bool)        ; … and the push changes a path matching one of them
(declare-const own-hook Bool)          ; the repository has a pre-push hook of its own

(assert (=> (not has-paths) (not outside)))
(assert (=> (not has-denied) (not denied-hit)))

; --- the situation: what a plugin is switched on for ------------------------------------------------------------

(declare-const vsc Bool)               ; the run's configuration switches vs-code on

(declare-const ps Bool)                ; the run's configuration runs project-setup
(declare-datatype Node ((n-unset) (n-ok) (n-bad)))   ; `.node`: unset, a major or exact release, anything else
(declare-const node Node)
(declare-const tools-set Bool)         ; `.tools` is set
(declare-const lists-bad Bool)         ; `.tools`, `.apt`, `.npm`, `.pip` or `.setup` is malformed (PS-10)
(declare-const npm-listed Bool)        ; `.npm` lists packages
(declare-const setup-set Bool)         ; `.setup` lists commands
(declare-const setup-node Bool)        ; … one of which calls node, npm, npx, pnpm, yarn or corepack
(declare-const setup-fails Bool)       ; … one of which fails at boot
(declare-const node-build-bad Bool)    ; the Node release has no build for the architecture, or fails its checksum

(assert (=> (not setup-set) (and (not setup-node) (not setup-fails))))
(assert (=> (not (= node n-ok)) (not node-build-bad)))

; --- what follows from it ------------------------------------------------------------------------------------

; Where git-workspace stops the run: GW-22, GW-42.
(assert (=> rb-default (and repo rb-there)))
(define-fun gw-cuts () Bool (and repo (not rb-there)))   ; a branch of RUN_BRANCH's name is cut afresh (GW-20)
(define-fun gw-stops () Bool (or (and gw gw-cuts (not cut-there)) (and gw repo rb-default)))
(define-fun gw-on () Bool (and gw (not gw-stops)))

(assert (=> push (and gw-on guard)))
(define-fun rejected () Bool (or other-ref outside denied-hit))

; Where project-setup stops the run: PS-05, PS-10.
(define-fun ps-stops () Bool (and ps (or (= node n-bad) lists-bad (and npm-listed (= node n-unset)))))
(define-fun ps-on () Bool (and ps (not ps-stops)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) ----------------------------------------------------------

(outcome startup (stops) false)                         ; the run stops with an error message
(outcome workspace (clone empty-repo) gw-on)            ; what /workspace holds
(outcome empty-repo (on-run-branch kept) (and gw-on (not repo)))   ; a project with no repo: where its empty repo is put
(outcome branch-name (run-branch) gw-on)                ; where the run's branch's name comes from
(outcome branch (checked-out fresh) (and gw-on repo))   ; origin's branch of that name checked out, or one cut afresh
(outcome cut-from (target default base given) (and gw-on gw-cuts))   ; what the run's branch is cut from
(outcome identity (group prefix agent) gw-on)           ; the commit identity
(outcome resume-brief (given) false)                    ; the agent is told it resumes the run
(outcome guarded-ref (run-branch) false)                ; the ref the guard takes as the run's branch
(outcome push-result (passes rejected) false)           ; what the guard does to the push
(outcome names-outside (every-one) false)               ; a rejection for push paths names the changed paths outside them
(outcome names-denied (every-one) false)                ; a rejection for denied push paths names the changed paths matching them
(outcome repo-hook (runs) false)                        ; the repository's own hook after the guard's checks

(outcome mirror (on-host) false)                        ; the run's /workspace mirrored on this machine

(outcome node-on-path (project-node none-of-its-own) ps-on) ; the Node project-setup puts on the agent's PATH
(outcome tools (all listed) ps-on)                      ; which recipes are built in
(outcome packages (installed) false)                    ; the packages of .apt, .npm, .pip
(outcome built-at (image-build) false)                  ; when the tools are built in
(outcome image-build (fails) false)                     ; the image build
(outcome setup-run (in-order-every-boot) false)         ; how the setup commands run
(outcome on-failure (go-on-brief) false)                ; what a failed setup command does
(outcome setup-brief (ran-not-to-repeat) false)         ; the briefing after setup commands all succeeded
(outcome node-warning (warned) false)                   ; the warning for setup commands that call Node

; --- REQUIREMENTS.md: Plugins › git-workspace ------------------------------------------------------------

(not-modelled GW-01@7a35d5c47a45 "when the plugin runs: PLG-05 in the configuration's model")
(clause GW-02@c5481d95596d (and gw-on repo) (workspace clone))
(clause GW-03@e76a6c19bae3 (and gw-on (not repo)) (workspace empty-repo))
(clause GW-03@e76a6c19bae3 (and gw-on (not repo) (not commits)) (empty-repo on-run-branch))
(clause GW-03@e76a6c19bae3 (and gw-on (not repo) commits) (empty-repo kept))
(clause GW-04@6fa5e0d43221 gw-on (branch-name run-branch))
(clause GW-05@3b16ae6bd4e8 (and gw-on repo rb-there (not rb-default)) (branch checked-out))
(clause GW-11@e617e6cae676 (and gw-on guard) (guarded-ref run-branch))
(clause GW-11@e617e6cae676 (and push (not rejected)) (push-result passes))
(clause GW-06@4b026e5fd3bf (and gw-on group-name) (identity group))
(clause GW-06@4b026e5fd3bf (and gw-on (not group-name) group-prefix) (identity prefix))
(clause GW-06@4b026e5fd3bf (and gw-on (not group-name) (not group-prefix)) (identity agent))
(clause GW-07@62983f7f78fd (and gw-on repo resumed rb-there (not rb-default)) (branch checked-out) (resume-brief given))
(clause GW-20@6b792869ac06 (and gw-on repo (not rb-there)) (branch fresh))
(not-modelled GW-08@576b63ff25b4 "what the briefing says, a standalone fact: no choice that can conflict")
(clause GW-09@9e66f3d4ac23 (and gw-on gw-cuts (not run-base) (not base-set) (not target-placeholder)) (cut-from target))
(clause GW-09@9e66f3d4ac23 (and gw-on gw-cuts (not run-base) (not base-set) target-placeholder) (cut-from default))
(clause GW-21@9d409c0ba58e (and gw-on gw-cuts (not run-base) base-set) (cut-from base))
(clause GW-40@06ca766321db (and gw-on gw-cuts run-base) (cut-from given))
(clause GW-22@cc6122ce6f6d (and gw gw-cuts (not cut-there)) (startup stops))
(clause GW-42@4cbf487bdb36 (and gw repo rb-default) (startup stops))
(clause GW-10@b942e587c0a0 (and push other-ref) (push-result rejected))
(clause GW-23@9fc2ad1e0f23 (and push (not rejected) own-hook) (repo-hook runs))
(clause GW-12@873b5f4db5de (and push outside) (push-result rejected))
(not-modelled GW-13@87c60d929500 "what a changed path is: the situation's outside and denied-hit")
(not-modelled GW-14@e6b98aa8af3d "what the changes are taken against (remote tip and merge base, intersected): the situation's outside and denied-hit")
(not-modelled GW-41@5c4efb4e9a4d "which paths a clean automatic merge with the base brings in, not counted as changed: the situation's outside and denied-hit")
(clause GW-15@c9c406a65595 (and push outside) (names-outside every-one))
(clause GW-16@fc44eec8994c (and push denied-hit) (push-result rejected))
(clause GW-17@ae6c10a61d2a (and push denied-hit) (names-denied every-one))
(not-modelled WEB-126@9625d42ea23a "what the plugin's part of the web UI lists: a standalone fact, no outcome of a provision or a push")

; --- REQUIREMENTS.md: Plugins › vs-code ------------------------------------------------------------------

(not-modelled VSC-01@aa607115bc5b "availability for every agent: no requiredAgent, PLG-08 in the configuration's model")
(clause VSC-02@39a251df951c vsc (mirror on-host))

; --- REQUIREMENTS.md: Plugins › project-setup ------------------------------------------------------------

(not-modelled PS-01@39b922b5550a "when the plugin runs: PLG-05 in the configuration's model")
(clause PS-02@3dd033656c52 ps-on (built-at image-build))
(clause PS-03@a6ece9dfd863 (and ps-on (= node n-ok)) (node-on-path project-node))
(clause PS-04@0f8d73191203 (and ps-on (= node n-unset)) (node-on-path none-of-its-own))
(clause PS-05@2c3b9d2bdaf0 (and ps npm-listed (= node n-unset)) (startup stops))
(clause PS-10@3473be388996 (and ps (or (= node n-bad) lists-bad)) (startup stops))
(clause PS-06@38e7c3ad9b84 (and ps-on (not tools-set)) (tools all))
(clause PS-06@38e7c3ad9b84 (and ps-on tools-set) (tools listed))
(clause PS-07@0e6c1f6c7afd ps-on (packages installed))
(clause PS-08@fa7d4394381b (and ps-on setup-set) (setup-run in-order-every-boot))
(clause PS-11@6004aeba2e50 (and ps-on setup-fails) (on-failure go-on-brief))
(clause PS-12@be1485536f7c (and ps-on setup-set (not setup-fails)) (setup-brief ran-not-to-repeat))
(clause PS-13@be5a52fa66d1 (and ps-on (= node n-unset) setup-node) (node-warning warned))
(clause PS-14@b9c9a8547ddc (and ps-on node-build-bad) (image-build fails))
(not-modelled PS-09@4c9df7debd91 "what the core image holds, a standalone fact: no outcome of the plugin's run")
