; The configuration's model (SPEC-28): which project file one run of the sandbox takes, or why it is
; refused; whether a plugin runs, is skipped or aborts the run, and whether it goes into the image;
; the run's own branch name and RUN_BRANCH; the branch the run's branch is cut from and the one its
; pull requests target; and what the
; plugin that grants permissions gives, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one start of the sandbox's run, whichever driver started it: `--project`, `--group`
; as given; the project file's keys (its group, a setting in the wrong file,
; its repo); one plugin, with its manifest (enabled by a switch or by its settings, its
; `requiredAgent`), its `enabled` and whether any of its settings is set in the run's configuration
; (the project file, the group's, the role's, laid side by side); the role's `targetBranch` for the
; group, the project's `roleTargetBranch` and the settings of the plugin that clones; the granting plugin's
; settings; one variable of the run's environment and one place a setting might come from. Refusals
; and aborts are the outcome `run`; which comes first is no matter here, and no requirement of these
; sections says the run goes on, so `run` need not be decided.

(sections
  "REQUIREMENTS.md: Configuration › Project file"
  "plugins/git-workspace/spec/REQUIREMENTS.md: Configuration › Project file"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Configuration › Project file"
  "src/services/sandbox/spec/REQUIREMENTS.md: Configuration › Project file"
  "src/interfaces/plugin/spec/REQUIREMENTS.md: Configuration › Plugin access to configuration"
  "plugins/git-workspace/spec/REQUIREMENTS.md: Settings › Target branch"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Settings › Target branch"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Settings › Run branch"
  "plugins/git-workspace/spec/REQUIREMENTS.md: Settings › Plugin settings"
  "plugins/token-auth/spec/REQUIREMENTS.md: Settings › Plugin settings"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Settings › Plugin settings"
  "drivers/web/spec/REQUIREMENTS.md: Settings › Environment"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Settings › Environment"
  "src/interfaces/plugin/spec/REQUIREMENTS.md: Settings › Environment"
  "REQUIREMENTS.md: Plugins › Enabling plugins"
  "src/interfaces/plugin/spec/REQUIREMENTS.md: Plugins › Enabling plugins"
  "plugins/permissions/spec/REQUIREMENTS.md: Plugins › permissions"
  "plugins/permissions/spec/SECURITY.md: Plugins › permissions")

; --- the situation: how the run was started --------------------------------------------------------------

; run.sh's arguments: `--project`, `--group`, both, or neither.
(declare-datatype Start ((st-project) (st-group) (st-both) (st-neither)))
(declare-const start Start)
(declare-const named-ok Bool)    ; --project's name is a project's
(declare-const group-ok Bool)    ; --group's name is one of the system's `groups`
(declare-const orch Bool)        ; --role is given and orchestrates --group's group (ORC-222)
(assert (=> (not (= start st-both)) (not orch)))   ; only of interest where both are given (CFG-24)

; --project alone, or with --group as an orchestrator's run on that project (ORC-231, CFG-24)
(define-fun by-project () Bool (and named-ok (or (= start st-project) (and (= start st-both) orch group-ok))))
(define-fun pfile () Bool by-project)                   ; a project file is the run's
(define-fun group-run () Bool (and (= start st-group) group-ok))    ; the project group's own run

; --- the situation: the project file's keys ---------------------------------------------------------------

; Its `group`: none, one of the system's `groups`, or another name.
(declare-datatype FileGroup ((fg-none) (fg-known) (fg-unknown)))
(declare-const file-group FileGroup)
(assert (=> (not pfile) (= file-group fg-none)))
(declare-const misplaced Bool)   ; a file of the configuration sets a key its owner declares for another (CFG-18)
(declare-const undeclared Bool)  ; the group's file, the role's part or settings.json sets a key no owner declares (CFG-26)

; The repo (the project file's own `repo`, CFG-04): none, a git URL, or something else (a path on this machine).
(declare-datatype Repo ((r-none) (r-url) (r-path)))
(declare-const repo Repo)
(assert (=> (not pfile) (= repo r-none)))   ; a group's run has no repo (CFG-22)
(define-fun has-repo () Bool (= repo r-url))

; --- the situation: one plugin ----------------------------------------------------------------------------

(declare-datatype PName ((p-clones) (p-tokens) (p-grants) (p-nested) (p-tools)
                         (p-routes) (p-forge) (switched)))   ; by what it does: clones, gives tokens, grants permissions, allows a Docker, sets tools up, serves routes, is a forge's; switched: any other
(declare-const pname PName)
; Enabled by its settings (`"enabledBy": "settings"`), as the manifests have it: PLG-05's list
; (the one that clones is switched).
(define-fun by-settings () Bool
  (or (= pname p-tokens) (= pname p-grants) (= pname p-nested)
      (= pname p-tools) (= pname p-routes)))
; Its `enabled` in the run's configuration: unset (absent, null or ""), on, off, or anything else.
(declare-datatype Switch ((sw-unset) (sw-on) (sw-off) (sw-bad)))
(declare-const sw Switch)
(declare-const configured Bool)  ; the configuration gives one of its settings a non-empty value (PLG-04)
; Its `requiredAgent`: none, the running agent, or another one.
(declare-datatype Required ((ra-none) (ra-match) (ra-other)))
(declare-const ra Required)
(assert (=> by-settings (= ra ra-none)))   ; PLG-05's plugins are each available for any agent

(define-fun switched-on () Bool (ite by-settings (and configured (= sw sw-unset)) (= sw sw-on)))
(define-fun plugin-runs () Bool (and switched-on (not (= ra ra-other))))

; --- the situation: the target branch and the plugin that clones ---------------------------------------------------

; The role's `targetBranch` for the project's group: unset, a name, or a name with `{branch}`.
(declare-datatype Target ((tb-unset) (tb-plain) (tb-braced)))
(declare-const role-tb Target)
(declare-const rtb Bool)         ; the project's `roleTargetBranch` (default true)
(assert (=> (not pfile) rtb))
(declare-const run-target Bool)  ; the run is given a target branch of its own (run.sh --target, SET-76)
(define-fun role-target () Bool (and (not run-target) rtb (not (= role-tb tb-unset))))   ; the target is the role's
(define-fun given-target () Bool (or run-target role-target))   ; the target is a named branch, not the default

(declare-const base-set Bool)    ; the project's setting of a base branch
(declare-const name-set Bool)    ; the group's setting of the commit identity
(declare-const prefix-set Bool)  ; the group's `branchPrefix`, the sandbox's own setting (SET-23)
(declare-datatype Guard ((bg-unset) (bg-on) (bg-off)))
(declare-const bg Guard)         ; the group's setting of the branch guard (default on)
(assert (=> (not pfile) (not base-set)))
(declare-const gw-on Bool)       ; the switch of the plugin that clones is on for the project (off by default)
(define-fun gw-runs () Bool gw-on)   ; available for any agent: PLG-08 never skips it
(assert (=> (= pname p-clones) (and (= gw-on (= sw sw-on)) (= ra ra-none))))
(declare-const manifest-prefix Bool)   ; the agent's manifest names a `branchPrefix`

(declare-const new-branch Bool)  ; origin has no branch of the run's branch's name (RUN_BRANCH), so it is cut (GW-20)

; --- the situation: the run's branch (Settings › Run branch) ----------------------------------------------

(declare-const resumed Bool)     ; the run is resumed, not created
(declare-const kept-branch Bool) ; the resumed run has its own branch name kept with it (SET-78)
(assert (=> (not resumed) (not kept-branch)))
(declare-const role-kept Bool)   ; the resumed run's record keeps its role (SET-83)
(assert (=> (not resumed) (not role-kept)))
(declare-const branch-given Bool) ; run.sh --branch names a branch
(declare-const run-base Bool)    ; the run is given a base branch of its own (run.sh --base, GW-40)
(declare-const pr Bool)          ; a forge plugin opens a pull request on the run's repo naming no base

; --- the situation: the plugin that grants permissions ----------------------------------------------------------------

(declare-datatype Flag ((f-unset) (f-true) (f-false)))
(declare-const sudo Flag)        ; `.sudo`
(declare-const home Flag)        ; installs into the agent's home
(declare-datatype Tools ((t-none) (t-valid) (t-invalid)))
(declare-const tools Tools)      ; `.tools`: none (unset or []), allowed tools, or anything else
(declare-const lacks Bool)       ; the image lacks a tool `.tools` lists
(assert (=> (not (= tools t-valid)) (not lacks)))
(assert (=> (= pname p-grants)
            (= configured (or (not (= sudo f-unset)) (not (= tools t-none)) (not (= home f-unset))))))
(define-fun perm () Bool (and (= pname p-grants) plugin-runs))   ; the granting plugin runs

; --- the situation: plugin access, the environment, a setting's source ------------------------------------

(declare-const key-set Bool)     ; the file, the plugin's section and the key plugin_config asks for exist

; A variable of the run's environment: one the web UI sets (SANDBOX_WEB_*), or any other.
(declare-datatype EnvVar ((ev-web) (ev-other)))
(declare-const ev EnvVar)
; Where a value of a setting is found: a file of the configuration, the run's --set, the sandbox's
; own directory, a .env file, the environment.
(declare-datatype Source ((src-files) (src-set) (src-own-dir) (src-dotenv) (src-env)))
(declare-const source Source)

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------

(outcome run (refused) false)
(outcome project-file (named none refused) true)
(outcome workspace (empty cloned nothing) (not (= repo r-path)))
(outcome host-clone (none) false)
(outcome config-value (value fallback) true)

(outcome plugin (runs off) true)
(outcome kept (settings) false)
(outcome image (in out) true)

(outcome target (given role repo-default) true)
(outcome target-var (handed none) true)
(outcome target-name (expanded) false)
(outcome target-required (no) false)
(outcome cut (run-base base target origin-head) (and has-repo new-branch gw-runs))
(outcome pr-base (target repo-default) (and has-repo pr))
(outcome identity (set prefix manifest) gw-runs)
(outcome prefix (set manifest dir) true)
(outcome own-name (worked-out kept) (or (not resumed) kept-branch))
(outcome run-branch (given own) true)
(outcome record-run (kept) (not resumed))                ; the record keeps the project and RUN_BRANCH (SET-82)
(outcome record-role (kept) (not resumed))               ; the record keeps the role and the parent run (SET-83)
(outcome record-target (kept unchanged) true)            ; the record's target branch: kept as resolved at creation (SET-88), left as it is on a resume
(outcome record-time (kept) true)                        ; the record keeps when the run was last started or resumed (SET-87)
(outcome resumed-as (record given-or-first) resumed)     ; the role and parent a resumed run runs with (SET-84, SET-85)
(outcome guard (on) false)

(outcome sudo-grant (all tools none) (and perm (not (= tools t-invalid))))
(outcome home-installs (on off) perm)
(outcome tool-built (in) false)

(outcome env-taken (taken ignored) true)
(outcome setting-from (taken ignored) true)

; --- Configuration › Project file -------------------------------------------------------------------------

(not-modelled CFG-01@8418a1d82436 "a standalone fact: where a project's settings are read from and how the file is laid out")
(clause CFG-02@79a74e7bb353 (or (= source src-files) (= source src-set)) (setting-from taken))
(clause CFG-02@79a74e7bb353 (not (or (= source src-files) (= source src-set))) (setting-from ignored))
(clause CFG-03@df47d6f2841a by-project (project-file named))
(clause CFG-21@abcc63586bc6 (and (or (= start st-project) (= start st-both)) (not named-ok)) (project-file refused) (run refused))
(clause CFG-22@a4b01d87d522 group-run (project-file none))
(clause CFG-23@bcd622c853d9 (and (or (= start st-group) (= start st-both)) (not group-ok)) (project-file refused) (run refused))
(clause CFG-24@1a09b9960e74 (and (= start st-both) (not orch)) (project-file refused) (run refused))
(not-modelled CFG-04@1d36f0e07e95 "a standalone fact: which setting is the repo (the situation's repo)")
(clause CFG-05@89c6f92bf9f6 (= repo r-none) (workspace empty))
(clause CFG-08@cc64e4dec28b (= repo r-path) (run refused))
(clause CFG-09@a78c1d338cc2 has-repo (host-clone none))
(clause CFG-16@687d5fd9dc8e (and has-repo gw-runs) (workspace cloned))
(clause CFG-28@1542e307cdbe (and has-repo (not gw-runs)) (workspace nothing))
(clause CFG-20@5bfcbe7681d4 (= start st-neither) (project-file refused) (run refused))
(not-modelled CFG-12@af6670d4841d "a standalone fact: what a project file may leave out; CFG-19 refuses one without a group")
(not-modelled CFG-17@e9f821c91b36 "a standalone fact: CFG-15 gives a plugin its fallback where there is no project file")
(not-modelled CFG-13@72dff4597dbb "a standalone fact: what crosses into the container, no outcome of the configuration")
(clause CFG-18@4083363f8416 misplaced (run refused))
(clause CFG-26@410e0b0e8313 undeclared (run refused))
(not-modelled CFG-27@62836918374f "says only what does not refuse the run; no requirement of these sections says the run goes on")
(clause CFG-19@f4c12465c3d9 (and pfile (not (= file-group fg-known))) (run refused))
(not-modelled CFG-29@0b38ef187722 "where the settings are kept: a standalone fact, no outcome of a run")
(not-modelled CFG-30@a9cab478bd6f "what an import changes: no outcome of a run")
(not-modelled CFG-31@001378f6e49c "what an export holds: no outcome of a run")
(not-modelled CFG-32@5f83002deb05 "which import is refused: it changes nothing, so no outcome of a run")
(not-modelled CFG-33@1f600a783f32 "which options there are: a standalone fact")

; --- Configuration › Plugin access to configuration -------------------------------------------------------

(clause CFG-14@33a7affc3666 key-set (config-value value))
(clause CFG-15@1a599961e030 (not key-set) (config-value fallback))

; --- Settings › Target branch -----------------------------------------------------------------------------

(clause SET-13@db128b4e622d role-target (target role))
(clause SET-13@db128b4e622d (and (not run-target) (= role-tb tb-unset)) (target repo-default))
(clause SET-76@9dee46c0ab54 run-target (target given))
(clause SET-37@4d62a8ccb29f given-target (target-var handed))
(clause SET-37@4d62a8ccb29f (not given-target) (target-var none))
(clause SET-15@55d99a485329 (and has-repo pr given-target) (pr-base target))
(clause SET-15@55d99a485329 (and has-repo pr (not given-target)) (pr-base repo-default))
(clause SET-16@b72f0a59503c (and role-target (= role-tb tb-braced) gw-runs) (target-name expanded))
(clause SET-38@7eaa74556579 (and role-target (= role-tb tb-braced)) (target-required no))
(clause SET-17@a02827d33848 (and (not rtb) (not run-target)) (target repo-default))

; --- Settings › Plugin settings ---------------------------------------------------------------------------

(not-modelled SET-19@3ed3b1ccfe9f "the shape of a token entry: the tokens' model's (TOK-03, TOK-38)")
(not-modelled SET-65@a94b65fe03b0 "the shape of a token entry: the tokens' model's (TOK-03, TOK-38)")
(clause SET-20@a28b1be8fff1 (and has-repo new-branch gw-runs run-base) (cut run-base))
(clause SET-20@a28b1be8fff1 (and has-repo new-branch gw-runs (not run-base) base-set) (cut base))
(clause SET-20@a28b1be8fff1 (and has-repo new-branch gw-runs (not run-base) (not base-set) (or run-target (and role-target (= role-tb tb-plain)))) (cut target))
(clause SET-20@a28b1be8fff1 (and has-repo new-branch gw-runs (not run-base) (not base-set) (not (or run-target (and role-target (= role-tb tb-plain)))))
  (cut origin-head))
(clause SET-21@b0f5c52596e6 (and gw-runs (not (= bg bg-off))) (guard on))
(not-modelled SET-39@4deac610273c "a guardrail's bypass (SEC-21): no outcome of the configuration")
(clause SET-22@8d3eea34cc0a (and gw-runs name-set) (identity set))
(clause SET-22@8d3eea34cc0a (and gw-runs (not name-set) prefix-set) (identity prefix))
(clause SET-22@8d3eea34cc0a (and gw-runs (not name-set) (not prefix-set)) (identity manifest))
(not-modelled SET-30@76a637c500a4 "a standalone fact: where a plugin's further settings are read and shown")

; --- Settings › Run branch -------------------------------------------------------------------------------

(clause SET-23@42e724796be1 prefix-set (prefix set))
(clause SET-23@42e724796be1 (and (not prefix-set) manifest-prefix) (prefix manifest))
(clause SET-23@42e724796be1 (and (not prefix-set) (not manifest-prefix)) (prefix dir))
(clause SET-78@52dff530980d (not resumed) (own-name worked-out))
(clause SET-79@b49305b0aa42 (and resumed kept-branch) (own-name kept))
(clause SET-80@fa3f2850c403 branch-given (run-branch given))
(clause SET-80@fa3f2850c403 (not branch-given) (run-branch own))
(clause SET-81@bee281d4c653 (and resumed (not kept-branch)) (run refused))
(clause SET-82@d3df8c330102 (not resumed) (record-run kept))
(not-modelled SET-86@3364d98d1dd4 "which branch an older record that keeps no RUN_BRANCH counts as: how a record is read, a standalone fact, cannot conflict")
(clause SET-88@be06c6edf5e1 (not resumed) (record-target kept))
(clause SET-88@be06c6edf5e1 resumed (record-target unchanged))
(clause SET-83@e8cfd6e94508 (not resumed) (record-role kept))
(clause SET-87@9ce1d76a655e true (record-time kept))
(clause SET-84@e19d03268f0c (and resumed role-kept) (resumed-as record))
(clause SET-85@d933b7f249d3 (and resumed (not role-kept)) (resumed-as given-or-first))

; --- Settings › Environment -------------------------------------------------------------------------------

(clause SET-31@53ab8db4d411 (not (= ev ev-other)) (env-taken taken))
(clause SET-31@53ab8db4d411 (= ev ev-other) (env-taken ignored))
(not-modelled SET-32@8f45d3b9e4ab "a standalone fact: what the web UI hands run.sh, which SET-31 takes")
(not-modelled SET-33@f2988fcf9e20 "a standalone fact: the host name a publishing plugin defaults to (DEV-59)")
(not-modelled SET-34@53efd1720c63 "a standalone fact: what the web UI hands run.sh, which SET-31 takes")
(not-modelled SET-40@1149d1f583de "a standalone fact: how the web UI serves a session's servers")

; --- Plugins › Enabling plugins ---------------------------------------------------------------------------

(clause PLG-01@c5bbc1bf7b36 (not switched-on) (plugin off))
(clause PLG-02@2f1b3f8e3aa1 (and (not by-settings) (= sw sw-on) (not (= ra ra-other))) (plugin runs))
(clause PLG-03@46393ec04216 (and (not by-settings) (= sw sw-bad)) (run refused) (plugin off))
(clause PLG-04@7b787d741ea4 (and by-settings configured (= sw sw-unset) (not (= ra ra-other))) (plugin runs))
(clause PLG-43@4e0f6f88bcc1 (and by-settings (not (= sw sw-unset))) (run refused) (plugin off))
(not-modelled PLG-05@f6f647a642c9 "which plugins PLG-04 and PLG-02 apply to: the situation's by-settings, from the manifests")
(not-modelled PLG-06@b54ce19220d3 "what the project's form saves: no outcome of a run")
(not-modelled PLG-07@f9f33e69f1ca "what the project's form shows: no outcome of a run")
(clause PLG-08@8f618e50fa04 (and switched-on (= ra ra-other)) (plugin off))
(clause PLG-13@374160cca71e (and switched-on (= ra ra-other)) (kept settings))
(clause PLG-09@fa54b34960a6 plugin-runs (image in))
(clause PLG-09@fa54b34960a6 (not plugin-runs) (image out))
(not-modelled PLG-10@f324390697d1 "when the image is rebuilt: the image build's (SPEC-27)")
(not-modelled PLG-11@0466c9eec14f "a run with no plugin at all: the model has one plugin at a time; CFG-05 gives its empty workspace")
(not-modelled PLG-12@a09f7bd7524b "a standalone fact: plugins do not depend on each other")

; --- Plugins › permissions --------------------------------------------------------------------------------

(clause PERM-01@6a52620cf7cf (and perm (not (= sudo f-true)) (= tools t-none)) (sudo-grant none))
(clause PERM-01@6a52620cf7cf (and perm (not (= home f-true))) (home-installs off))
(clause PERM-02@bdd12abf5134 (and perm (= sudo f-true)) (sudo-grant all))
(clause PERM-03@8855bf4fcda0 (and perm (= tools t-valid) (not (= sudo f-true))) (sudo-grant tools))
(clause PERM-12@8d3181308a89 (and perm (= tools t-invalid)) (run refused))
(clause PERM-11@1b19354aabb1 (and perm lacks) (tool-built in))
(clause PERM-04@4a75548dd12f (and perm (= home f-true)) (home-installs on))
(not-modelled PERM-09@39c1bb899927 "what the agent is told: no outcome of the configuration")

; SECURITY.md
(not-modelled PERM-10@82f84bd3d215 "a standalone fact: what the grants are not, a security boundary")
