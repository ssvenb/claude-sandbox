; The tokens' model (SPEC-32): the short-lived tokens of one configuration, a run's or a project's
; without a role (its view's, POLL-04), as token-auth mints them and hands them out through the token
; interface, what the github plugin does with them in the run and in the project's view, and the
; settings form on which a github-app token's permissions are chosen, as clauses "condition over
; situation variables → outcome values". FORMAL_MODEL.md says how it is read.
;
; A situation is one configuration as it starts (a run, whichever driver started it) or is shown in
; the project's view: the token entries its role and its group hold, the --set given, the entry's
; access and permissions, the user's authentications, the App's installation, whether a mint fails,
; whether the github plugin is on, and the repo. Beside it, one sheet of the settings form and one
; change of a box on it. token-auth is the model's one token provider, the github plugin its consumer.
; "Stop the run with an error message" is a stop: nothing after it (the image, the container) happens.

(sections
  "REQUIREMENTS.md: Plugins › The plugin interface › The token interface"
  "REQUIREMENTS.md: Plugins › token-auth"
  "REQUIREMENTS.md: Plugins › token-auth › Choosing a role's GitHub permissions"
  "REQUIREMENTS.md: Plugins › github"
  "SECURITY.md: Plugins › token-auth"
  "SECURITY.md: Plugins › github")

; --- the situation: the configuration --------------------------------------------------------------------

; A run (with a role), or a project's configuration without a role (its view's).
(declare-datatype Ctx ((run) (view)))
(declare-const ctx Ctx)
(define-fun in-run () Bool (= ctx run))
(define-fun in-view () Bool (= ctx view))

(declare-const grouped Bool)     ; the project (or the group's own run) is of a project group
(declare-const has-repo Bool)    ; the configuration has a repo (REPO_URL); a project group's run has one only where started on a project (ORC-231)
(declare-const group-run Bool)   ; the configuration is a project group's run (ORC-51)
(declare-const on-github Bool)   ; that repo is on GitHub, the App's host
(declare-const https Bool)       ; that repo's URL is an https one
; The entries the files hold for the project's group: its role's `tokens` (roles.json's groupSettings),
; the group's `hostTokens`, each of the kind github-app or gcp-service-account.
(declare-const role-gh Bool)
(declare-const role-gcp Bool)
(declare-const poll-gh Bool)
(declare-const poll-gcp Bool)
(declare-const set-gh Bool)      ; the run is given --set GH_AUTH=<auth>
(declare-const set-gcp Bool)     ; the run is given --set GCP_AUTH=<auth>
(declare-const entries-wrong Bool) ; the run's list holds a second entry of a kind, an unknown kind, or an auth naming none
; The configuration's github-app entry: its access, its permissions where set, whether either is
; wrong (TOK-38), whether its permissions write contents or anything, its non-empty path lists.
(declare-datatype Access ((a-write) (a-merge) (a-review) (a-read)))
(declare-const access Access)
(declare-const perms-set Bool)
(declare-const perms-wrong Bool)
(declare-const perms-contents-write Bool)
(declare-const perms-any-write Bool)
(declare-const allowed Bool)     ; non-empty allowedPaths
(declare-const denied Bool)      ; non-empty deniedPaths
(declare-const key-bad Bool)     ; the github-app authentication's private key is missing or unreadable
(declare-const gcp-bad Bool)     ; the gcp-service-account authentication is wrong (TOK-68)
(declare-const owns Bool)        ; an installation of the App owns the repo
(declare-const lacks Bool)       ; that installation grants a permission the token asks for lower or not at all
(declare-const gh-mint-fails Bool)  ; a github-app mint, where one is made, fails or prints no token
(declare-const gcp-mint-fails Bool) ; a gcp mint, where one is made, fails or prints no token
(declare-const says Bool)        ; a mint that succeeds writes to its standard error
(declare-const granted-write Bool) ; the run's github-token is granted write on some permission
(declare-const github-on Bool)   ; the github plugin is enabled for the project's group
(declare-const refresh-fails Bool) ; a later refresh of the run's tokens fails
(declare-const kept-fresh Bool)  ; view: a token for the same request was minted less than 40 minutes ago
(declare-const api-error Bool)   ; view: GitHub answers the github plugin's sources with an error, or not at all
(declare-const rate-answer Bool) ; view: that error says that a rate limit is exceeded (GH-45)
(declare-const paused Bool)      ; view: an earlier call of the same job worker got such an answer, and its time has not passed (GH-45)
(declare-const has-last Bool)    ; view: the polling service keeps a last result of the source (POLL-12)
(declare-const pulls-earlier Bool)  ; view: pulls' job worker has an earlier result (GH-43)
(declare-const pulls-changed Bool)  ; view: one of the two lists changed since that result was asked for (GH-42)
(declare-const pulls-old Bool)      ; view: 5 minutes or more have passed since it was asked for (GH-43)
; The group's hostTokens as its file holds them, which the web UI may not have written (TOK-63): an
; entry not of a role's tokens entry's shape (TOK-03, TOK-38), the github-app one, the gcp one.
(declare-const poll-wrong Bool)
(declare-const poll-gh-wrong Bool)
(declare-const poll-gcp-wrong Bool)

(assert (=> in-view (and (not set-gh) (not set-gcp) (not entries-wrong) (not refresh-fails))))
(assert (=> in-run (not kept-fresh)))
(assert (=> group-run (and in-run grouped)))
(assert (=> (not grouped) (and (not role-gh) (not role-gcp) (not poll-gh) (not poll-gcp))))
(assert (=> (not has-repo) (and (not on-github) (not https))))
(assert (=> (not on-github) (not owns)))
(assert (=> (not perms-set) (and (not perms-contents-write) (not perms-any-write))))
(assert (=> perms-contents-write perms-any-write))
(assert (=> lacks says))                        ; TOK-13's warning is what the minter writes
(assert (=> key-bad gh-mint-fails))
(assert (=> (and has-repo (not owns)) gh-mint-fails))  ; no installation owns it: the App's lookup fails
(assert (=> kept-fresh owns))                   ; a kept token was minted for an installation that owns the repo
(assert (=> poll-gh-wrong (and poll-gh poll-wrong)))
(assert (=> poll-gcp-wrong (and poll-gcp poll-wrong)))

; The configuration's entries: a run's its role's, a view's its group's hostTokens.
(define-fun gh-entry () Bool (ite in-run role-gh poll-gh))
(define-fun gcp-entry () Bool (ite in-run role-gcp poll-gcp))
(define-fun tok-on () Bool (or gh-entry gcp-entry))          ; token-auth runs (TOK-01)
(define-fun gh-kind () Bool (and tok-on (or gh-entry (and in-run set-gh))))   ; GH_AUTH resolved
(define-fun gcp-kind () Bool (and tok-on (or gcp-entry (and in-run set-gcp))))
(assert (=> (and in-view perms-wrong) poll-gh-wrong))   ; TOK-38's shape is part of TOK-63's
; Without a github-app entry (--set GH_AUTH alone), the entry's settings are their defaults (TOK-08).
(assert (=> (not gh-entry)
  (and (= access a-write) (not perms-set) (not perms-wrong) (not allowed) (not denied))))
(define-fun contents-write () Bool (ite perms-set perms-contents-write (or (= access a-write) (= access a-merge))))
(define-fun asks-write () Bool (ite perms-set perms-any-write (not (= access a-read))))
(assert (=> granted-write asks-write))

; A run's stops, in their order: its entries (before any host stage), token-auth's host stage, the
; first mint once every host stage is done (TOK-09), before the image is built.
(define-fun stop-entries () Bool (and in-run entries-wrong))
(define-fun stop-key () Bool (and in-run gh-kind key-bad))
(define-fun stop-perms () Bool (and in-run gh-kind perms-wrong))
(define-fun stop-gcp () Bool (and in-run gcp-kind gcp-bad))
(define-fun early-stop () Bool (or stop-entries stop-key stop-perms stop-gcp))
(define-fun gh-registered () Bool (and in-run github-on gh-kind))   ; GH-03's credentials
(define-fun stop-mint () Bool (and in-run (or (and gh-registered gh-mint-fails) (and gcp-kind gcp-mint-fails))))
(define-fun stops () Bool (or early-stop stop-mint))

; A github-app request: a view's kept token is reused, minting nothing (TOK-58); a wrong entry fails it,
; minting nothing (TOK-63 for a view's), which the interface answers as a failed mint (PLG-36).
(define-fun gh-mints () Bool (not (and in-view kept-fresh)))
(define-fun gh-fails () Bool (or perms-wrong (and in-view poll-gh-wrong) (and gh-mints gh-mint-fails)))
(define-fun gcp-fails () Bool (or (and in-view poll-gcp-wrong) gcp-mint-fails))
(define-fun gh-ok () Bool (and gh-kind (not gh-fails)))
(define-fun view-token () Bool (and in-view has-repo gh-ok))     ; the view's github-token
(define-fun mounted () Bool (and gh-registered (not stops)))     ; the run has its GitHub tokens
(assert (=> api-error (and view-token (not paused))))   ; a paused source asks nothing, so nothing answers
(assert (=> rate-answer api-error))
(assert (=> paused view-token))
(assert (=> (or pulls-changed pulls-old) pulls-earlier))
(define-fun gh-answers () Bool (and view-token (not api-error) (not paused)))

; --- the situation: the settings form ----------------------------------------------------------------------

; The sheet showing a github-app token: none, a role's (for a project group), a group's hostTokens'.
(declare-datatype Sheet ((no-sheet) (role-sheet) (group-sheet)))
(declare-const sheet Sheet)
(define-fun form () Bool (not (= sheet no-sheet)))
(declare-const saved Bool)        ; the token's permissions are set
(declare-const fetch-fails Bool)  ; the accepted permissions of some or all repos cannot be fetched
(declare-const lacking Bool)      ; some repo's installation lacks a listed permission
(declare-const form-contents-write Bool) ; the token's contents permission is Write on the form
(declare-const needs-below Bool)  ; contents, pull_requests, checks or statuses below read
(declare-datatype Change ((no-change) (tick-read) (tick-write) (untick-read) (untick-write)))
(declare-const change Change)     ; the box the user changes, of a permission other than metadata
(declare-datatype Level ((l-none) (l-read) (l-write)))
(declare-const before Level)      ; that permission before the change
(declare-const saves-poll-wrong Bool) ; the user saves a group's settings whose hostTokens entry is of the wrong shape
(declare-const saves-role-wrong Bool) ; the user saves a role's settings whose tokens entry is of the wrong shape

(assert (=> (not form) (and (= change no-change) (not saved) (not fetch-fails) (not lacking)
                            (not form-contents-write) (not needs-below))))
(assert (=> (= sheet group-sheet) (and (not fetch-fails) (not lacking))))   ; it asks nothing (TOK-70)
(assert (=> (= change tick-read) (= before l-none)))        ; a box is ticked only where it is not
(assert (=> (= change tick-write) (not (= before l-write))))
(assert (=> (= change untick-read) (not (= before l-none))))
(assert (=> (= change untick-write) (= before l-write)))

; --- the situation: a forge operation the github plugin provides (GH-26) -----------------------------------

; The polling service runs it for the orchestrator driver in the project's configuration without a
; role (TOK-54, PLG-58), where the github plugin is enabled for the project's group.
(declare-datatype Op ((op-none) (op-create) (op-merge)))
(declare-const op Op)
(define-fun forge () Bool (not (= op op-none)))
(assert (=> forge (and in-view github-on)))
(declare-const br-on-repo Bool)    ; forge.create-branch: the repo has a branch `name` already
(declare-const pr-base-ok Bool)    ; forge.merge: the pull request's base is `base`
(declare-const pr-merged Bool)     ; it is merged already
(declare-const pr-closed Bool)     ; it is closed without being merged
(declare-const pr-draft Bool)      ; it is a draft
(declare-const pr-ci-pass Bool)    ; its CI passes on its head commit (GH-14)
(declare-const pr-approved Bool)   ; an approving review, no reviewer whose latest review requests changes
(declare-const gh-refuses Bool)    ; GitHub refuses or does not answer what the operation asks (GH-32)
(assert (=> pr-merged (and (not pr-closed) (not pr-draft))))
(assert (=> (not (= op op-create)) (not br-on-repo)))
(assert (=> (not (= op op-merge)) (and (not pr-base-ok) (not pr-merged) (not pr-closed) (not pr-draft) (not pr-ci-pass) (not pr-approved))))
(assert (=> (not forge) (not gh-refuses)))
(define-fun forge-can () Bool (and has-repo on-github gh-ok))      ; GitHub is asked at all (GH-31)
(define-fun forge-answered () Bool (and forge forge-can (not gh-refuses)))
(define-fun merge-bad () Bool
  (or (not pr-base-ok) (and (not pr-merged) (or pr-closed pr-draft (not pr-ci-pass) (not pr-approved)))))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome run-stops (yes) false)
(outcome token-auth (runs off) (not stop-entries))
(outcome takes-role (yes no) true)          ; the configuration takes a role's tokens
(outcome takes-poll (yes no) true)          ; the configuration takes the group's hostTokens
(outcome gcp-tools (in out) (and in-run (not stops)))
(outcome auth-from (set) false)             ; a kind's tokens minted from --set's authentication
(outcome gh-answer (token none failed) (not early-stop))   ; the token interface's answer for github-token
(outcome gcp-answer (token none failed) (not early-stop))  ; for gcp-token
(outcome gh-scope (repo every) (and gh-ok (not early-stop)))
(outcome installation (owner first) (and gh-ok gh-mints (not early-stop)))
(outcome gh-asks (perms acc-write acc-merge acc-review acc-read as-all)
  (and gh-kind (not perms-wrong) (not early-stop)))
(outcome gh-metadata (read) false)
(outcome capped (yes) false)
(outcome warns (yes) false)
(outcome all-issues (write read) (and in-run gh-kind (not perms-wrong) (not early-stop)))
(outcome push-paths (patterns none) (and in-run gh-kind contents-write (not perms-wrong) (not early-stop)))
(outcome denied-paths (patterns none) (and in-run gh-kind contents-write (not perms-wrong) (not early-stop)))
(outcome view-mint (reused minted none) (and in-view gh-kind has-repo))
(outcome gcp-mint (minted none) false)
(outcome polling (goes-on) false)          ; the polling service (POLL-04)
(outcome entry-note (named) false)         ; the project's view names a wrongly shaped hostTokens entry
(outcome refresh (replaced kept) (and in-run (not stops) (or mounted gcp-kind)))
(outcome save (refused) false)
; The run's GitHub side (the github plugin).
(outcome gh-cli (in) false)
(outcome gh-mount (tokens none) (and in-run github-on (not stops)))
(outcome mount-from (run-tokens poll-tokens) false)
(outcome gh-login (token nothing) (and in-run github-on (not stops)))
(outcome git-repo (token none) (and in-run github-on (not stops) https))
(outcome git-other (all-token none) (and in-run github-on (not stops)))
(outcome brief (granted nothing) (and in-run github-on (not stops)))
(outcome brief-ci (yes no) (and in-run github-on (not stops)))
(outcome brief-file-issue (yes no) (and in-run github-on (not stops) (or granted-write (not gh-kind))))
; The project's view (the github plugin's sources).
(outcome view-lists (yes no kept) (and in-view github-on))
(outcome branches (listed cannot none kept) (and in-view github-on))
(outcome default-named (yes) false)         ; the view names the repo's default branch, for the start box
(outcome merged (listed) false)
(outcome view-note (no-token api-error rate-limit none) false)
(outcome pulls-asks (full lists-only nothing) (and github-on on-github view-token (not api-error)))  ; what a call of pulls asks GitHub for
; The settings form.
(outcome form-asks (yes no) form)
(outcome form-lists (union own) form)
(outcome form-boxes (saved access) form)
(outcome form-why (said) false)
(outcome form-mark (repos) false)
(outcome box (none read write) (and form (not (= change no-change))))
(outcome form-sets (boxes) false)
(outcome metadata-box (read-fixed) form)
(outcome form-warn (needs) false)
(outcome allowed-shown (yes no) form)
(outcome denied-shown (yes no) form)
(outcome paths-note (shown) false)         ; the paths have no effect without a role
(outcome provides (forge-ops) false)       ; the github plugin provides forge.create-branch and forge.merge
(outcome forge-result (created existed merged already failed) forge)
(outcome forge-asks (nothing) false)       ; the operation asks GitHub nothing

; --- The plugin interface › The token interface ---------------------------------------------------------

(not-modelled PLG-33@0b8f081b269e "what the interface lets plugins do: the model has token-auth as the one provider and the github plugin as the consumer")
(not-modelled PLG-34@d75118bd7b49 "which plugins' providers a request reaches: the model's one provider, token-auth, answers where it runs; PLG-35 decides the answer where it does not")
(clause PLG-35@ebbf84a7dcfa (not gh-kind) (gh-answer none))
(clause PLG-35@ebbf84a7dcfa (not gcp-kind) (gcp-answer none))
(clause PLG-36@ca9c620d16ea (and gh-kind gh-fails) (gh-answer failed))
(clause PLG-36@ca9c620d16ea (and gcp-kind gcp-fails) (gcp-answer failed))

; --- Plugins › token-auth --------------------------------------------------------------------------------

(clause TOK-01@b68300b58504 tok-on (token-auth runs))
(not-modelled TOK-02@a54a49bc0b7f "where a token is minted and from what: a standalone fact (SEC-09), no outcome of a configuration")
(not-modelled TOK-03@bf59d6d0ee49 "the shape of a list of entries; a run's refusal of another is TOK-66's (the situation's entries-wrong), a view's TOK-63's (poll-wrong), the role form's TOK-65's")
(clause TOK-66@a9c22b8c5145 stop-entries (run-stops yes))
(clause TOK-04@272934a9e713 (and in-run grouped) (takes-role yes))
(clause TOK-04@272934a9e713 (and in-run (not grouped)) (takes-role no))
(clause TOK-05@3039fbcf9b28 (and in-run (not gcp-kind)) (gcp-tools out))
(clause TOK-06@a18f4ebff817 (not tok-on) (token-auth off) (gcp-tools out))
(not-modelled TOK-07@acaefe77e950 "how an entry's authentication fills its kind's variables (AUTH-18's): the model's situation is the kinds that are filled")
(clause TOK-08@5472a3456063 (and in-run tok-on (or set-gh set-gcp)) (auth-from set))
(not-modelled TOK-09@79f7e85d684d "when the first mint is (the order of a run's steps), which TOK-11's stop follows")
(clause TOK-10@fb4c6a6e3b3d (and gh-ok gh-mints has-repo) (installation owner))
(clause TOK-11@fc2b5763bf17 (and stop-mint (not early-stop)) (run-stops yes))
(clause TOK-12@e91a09f393c7 (and says (or (and gh-ok gh-mints) (and gcp-kind (not gcp-fails)))) (warns yes))
(clause TOK-13@c2a20b476445 (and gh-ok gh-mints lacks) (capped yes) (warns yes))
(clause TOK-35@5222e7c73f5f (and gh-kind has-repo (not group-run) perms-set (not perms-wrong)) (gh-asks perms))
(clause TOK-36@7ed4c33ec53c (and gh-kind has-repo (not group-run) (not perms-set) (not perms-wrong) (= access a-write)) (gh-asks acc-write))
(clause TOK-36@7ed4c33ec53c (and gh-kind has-repo (not group-run) (not perms-set) (not perms-wrong) (= access a-merge)) (gh-asks acc-merge))
(clause TOK-36@7ed4c33ec53c (and gh-kind has-repo (not group-run) (not perms-set) (not perms-wrong) (= access a-review)) (gh-asks acc-review))
(clause TOK-36@7ed4c33ec53c (and gh-kind has-repo (not group-run) (not perms-set) (not perms-wrong) (= access a-read)) (gh-asks acc-read))
(clause TOK-37@822431c0c730 gh-kind (gh-metadata read))
(clause TOK-38@79dc9beac133 (and stop-perms (not stop-entries)) (run-stops yes))
(clause TOK-67@5d6b460d9e4b (and stop-key (not stop-entries)) (run-stops yes))
(not-modelled TOK-14@d60dbc43b594 "when tokens are minted again (every 40 minutes): timing, no outcome of the model")
(not-modelled TOK-15@d771b6421bd1 "how the refresh deadline is tracked: timing, no outcome of the model")
(clause TOK-16@c9063282b3df (and in-run (not stops) (or mounted gcp-kind) refresh-fails) (refresh kept))
(not-modelled TOK-17@5e041ee1c045 "where a refresh attempt is not written and where the run says it is logged: a standalone fact, no outcome of the model")
(not-modelled TOK-74@ff09cfcd6223 "how a refresh is logged (levels, once per reason): a logging convention, no outcome of the model")
(not-modelled TOK-75@574b072b7231 "the authentication types that are declared: a standalone fact of the manifest, no outcome of a run")
(clause TOK-19@cbd496291039 (and in-run (not stops) (or mounted gcp-kind) (not refresh-fails)) (refresh replaced))
(clause TOK-21@07862aa16c67 (and in-run gh-ok has-repo (not group-run)) (gh-answer token) (gh-scope repo))
(clause TOK-33@3d66f8e2e883 (and in-run gh-kind (not perms-wrong) asks-write) (all-issues write))
(clause TOK-33@3d66f8e2e883 (and in-run gh-kind (not perms-wrong) (not asks-write)) (all-issues read))
(clause TOK-69@01e37a25dfe5 (and gh-ok (or group-run (not has-repo))) (gh-answer token) (gh-scope every))
(clause TOK-69@01e37a25dfe5 (and gh-ok gh-mints (not has-repo)) (installation first))
(clause TOK-69@01e37a25dfe5 (and gh-kind (or group-run (not has-repo)) (not perms-wrong)) (gh-asks as-all))
(not-modelled TOK-60@d9cc0907ce39 "what the token is granted: the asked permissions TOK-35, TOK-36 decide, capped as TOK-13 says")
(clause TOK-40@fd80be89d517 (and in-run gh-kind contents-write (not perms-wrong) allowed) (push-paths patterns))
(clause TOK-40@fd80be89d517 (and in-run gh-kind contents-write (not perms-wrong) (not allowed)) (push-paths none))
(clause TOK-61@82e44bab6041 (and in-run gh-kind contents-write (not perms-wrong) denied) (denied-paths patterns))
(clause TOK-61@82e44bab6041 (and in-run gh-kind contents-write (not perms-wrong) (not denied)) (denied-paths none))
(clause TOK-54@e2adf1aa956f (and in-view grouped) (takes-poll yes))
(clause TOK-54@e2adf1aa956f (and in-view (not grouped)) (takes-poll no))
(clause TOK-56@6c1fa3a6b6f8 (and in-view gh-ok has-repo) (gh-answer token) (gh-scope repo))
(not-modelled TOK-73@a021ceff5504 "the reuse time token-auth answers with: that a view's github-token is reused 40 minutes is TOK-58's outcome (view-mint); a run's token's reuse is no outcome of the model")
(clause TOK-57@ddb4d7d3f745 saves-poll-wrong (save refused))
(clause TOK-63@65897b522b3c (and in-view poll-gh-wrong) (view-mint none))
(clause TOK-63@65897b522b3c (and in-view poll-gcp-wrong) (gcp-mint none))
(clause TOK-63@65897b522b3c (and in-view poll-wrong) (polling goes-on) (entry-note named))
(clause TOK-65@2dba8a01452f saves-role-wrong (save refused))
(clause TOK-27@6720359216de (and in-run gcp-kind) (gcp-tools in))
(clause TOK-28@73a5c9b53980 (and gcp-kind (not gcp-fails)) (gcp-answer token) (gcp-mint minted))
(clause TOK-68@51cc347b4a1e (and stop-gcp (not stop-entries)) (run-stops yes))
(not-modelled TOK-29@478f9258d61d "how the container takes the service account as its identity: a standalone fact of the container")
(not-modelled TOK-30@a70993cd1687 "how gcloud reads its token: a standalone fact of the container")
(not-modelled TOK-31@d54fad6ecb21 "how the client libraries find the token: a standalone fact of the container")
(not-modelled TOK-32@c7be1915fcf9 "what the agent gets of a GCP token: a standalone fact (SEC-09), no outcome of the model")

; --- Plugins › token-auth › Choosing a role's GitHub permissions ------------------------------------------

(clause TOK-41@9c1424b340f2 (= sheet role-sheet) (form-asks yes))
(clause TOK-70@d05b3cfa0b0f (= sheet group-sheet) (form-asks no) (form-lists own))
(clause TOK-42@e1a9eb15a6bf (= sheet role-sheet) (form-lists union))
(clause TOK-43@41ba0f274566 (and form saved) (form-boxes saved))
(clause TOK-44@5755eee1f604 (and (= sheet role-sheet) lacking) (form-mark repos))
(clause TOK-45@31a669b2ce54 (and form (= change tick-write)) (box write))
(clause TOK-46@258d90ee278f (and form (= change untick-read)) (box none))
(clause TOK-71@268be8899ec7 (and form (or (= change tick-read) (= change untick-write))) (box read))
(clause TOK-52@4c8c089dd636 (and form (not saved)) (form-boxes access))
(clause TOK-52@4c8c089dd636 (and form (not saved) (not (= change no-change))) (form-sets boxes))
(clause TOK-48@0c92eb96ff2a form (metadata-box read-fixed))
(clause TOK-49@0a623940a505 (and (= sheet role-sheet) fetch-fails) (form-why said))
(clause TOK-50@c79cc4374e7f (and form needs-below) (form-warn needs))
(clause TOK-51@40a8709fa05a (and form form-contents-write) (allowed-shown yes))
(clause TOK-51@40a8709fa05a (and form (not form-contents-write)) (allowed-shown no))
(clause TOK-62@6f5e6ae130af (and form form-contents-write) (denied-shown yes))
(clause TOK-62@6f5e6ae130af (and form (not form-contents-write)) (denied-shown no))
(clause TOK-64@e55185044a23 (and (= sheet group-sheet) form-contents-write) (paths-note shown))

; --- Plugins › github ------------------------------------------------------------------------------------

(not-modelled GH-01@5f875211b338 "where the github plugin is switched on: the situation's github-on")
(clause GH-02@b4598e409bbd (and in-run github-on) (gh-cli in))
(clause GH-03@fca307761dc9 gh-registered (gh-mount tokens))
(clause GH-04@00497f7b2190 mounted (gh-login token))
(not-modelled GH-05@d3e2bf323656 "a later change of the token: timing, no outcome of the model")
(clause GH-06@f60da8dd924c (and mounted https) (git-repo token))
(clause GH-07@225f85e2474b mounted (git-other all-token))
(not-modelled GH-08@8fce0a3e465c "the base of a pull request gh opens: no outcome of the model")
(clause GH-09@28248afe4ca5 mounted (brief granted))
(clause GH-10@619b8df18820 mounted (brief-ci yes))
(clause GH-23@9e8ac41bd845 (and mounted granted-write) (brief-file-issue yes))
(clause GH-11@eeaf5d952943 (and in-run github-on (not gh-kind))
  (gh-mount none) (gh-login nothing) (git-repo none) (git-other none) (brief nothing) (brief-ci no) (brief-file-issue no))
(clause GH-12@b07229a32df5 (and github-on on-github gh-answers) (view-lists yes))
(clause GH-13@66a85a467a45 (and github-on on-github gh-answers) (branches listed))
(clause GH-33@1067d32086f4 (and github-on on-github gh-answers) (default-named yes))
(not-modelled GH-14@439cda592385 "a pull request's CI status from its checks: a fact of one pull request, no outcome of the model")
(clause GH-15@5cf27f6b98db (and github-on on-github gh-answers) (merged listed))
(not-modelled GH-16@31b65b9b484f "an offer with a run's last session, for the pull request on the branch its record keeps: the web UI's tidy-up, no outcome of the model")
(not-modelled GH-17@b51f8cb1d503 "what closing a pull request does: no outcome of the model")
(not-modelled GH-18@721b42f1b277 "how often the sources are polled (pulls and branch-ci every 10 s, the others every 60 s): timing, no outcome of the model")
(not-modelled GH-19@1af187386652 "the role an issue's Resolve runs as: a setting of this machine, no outcome of the model")
(clause GH-21@2fe87b16c8d9 (and in-view github-on has-repo (not view-token)) (view-note no-token) (pulls-asks nothing))
(clause GH-21@2fe87b16c8d9 (and in-view github-on has-repo (not view-token) has-last) (view-lists kept) (branches kept))
(clause GH-21@2fe87b16c8d9 (and in-view github-on has-repo (not view-token) (not has-last)) (view-lists no) (branches cannot))
(clause GH-24@22be725a1b80 (and in-view github-on (not has-repo)) (view-lists no) (branches none) (view-note none))
(clause GH-25@7bc5e0057e1b (and in-view github-on api-error has-last) (view-lists kept) (branches kept))
(clause GH-25@7bc5e0057e1b (and in-view github-on api-error (not has-last)) (view-lists no) (branches cannot))
(clause GH-25@7bc5e0057e1b (and in-view github-on api-error (not rate-answer)) (view-note api-error))
(clause GH-26@6f0fd6e55e5a (and in-view github-on) (provides forge-ops))
(clause GH-27@d0a77164720f (and (= op op-create) forge-answered (not br-on-repo)) (forge-result created))
(clause GH-27@d0a77164720f (and (= op op-create) forge-answered br-on-repo) (forge-result existed))
(clause GH-28@c3e1efc158cd (and (= op op-merge) forge-answered pr-base-ok (not pr-merged) (not pr-closed) (not pr-draft) pr-ci-pass pr-approved) (forge-result merged))
(clause GH-29@05c7a8e00cc2 (and (= op op-merge) forge-answered pr-base-ok pr-merged) (forge-result already))
(clause GH-30@bf531ff9815a (and (= op op-merge) merge-bad) (forge-result failed))
(clause GH-31@7a3aefa4b3ba (and forge (not forge-can)) (forge-result failed) (forge-asks nothing))
(clause GH-32@c3ac79431c0b (and forge forge-can gh-refuses) (forge-result failed))
(not-modelled GH-34@bf6ddf4010ec "which events the manifest declares per source, and that both sources have an events function: a standalone fact of the plugin; an undeclared one is the polling model's POLL-42")
(not-modelled GH-35@2d539daec2ff "what the pulls source's result holds of each pull request: a fact of one result, no outcome of the model")
(not-modelled GH-36@18c1776aec1f "which CI events two results of pulls make: a fact of two results, no outcome of the model")
(not-modelled GH-37@4a4a7c45b3ce "which pushed events two results of pulls make: a fact of two results, no outcome of the model")
(not-modelled GH-38@95b7f1dccba3 "which ready and draft events two results of pulls make: a fact of two results, no outcome of the model")
(not-modelled GH-39@67783fc7c993 "which review events two results of pulls make: a fact of two results, no outcome of the model")
(not-modelled GH-40@f471dbff651a "which merged events two results of pulls make: a fact of two results, no outcome of the model")
(not-modelled GH-41@9067fe5d51a4 "the branch-ci source and the events two of its results make: a fact of two results, no outcome of the model; where GitHub fails it, GH-25's note")
(clause GH-42@ea854096f74f (and github-on on-github gh-answers pulls-earlier (not pulls-changed) (not pulls-old)) (pulls-asks lists-only))
(clause GH-43@d3ba7271facb (and github-on on-github gh-answers (or (not pulls-earlier) pulls-changed pulls-old)) (pulls-asks full))
(not-modelled GH-44@27cd361b5544 "branch-ci's conditional request and its earlier result: a fact of two results, no outcome of the model")
(clause GH-45@1368d1716abb (and github-on on-github paused) (pulls-asks nothing))
(clause GH-46@3c57ba63e18c (and in-view github-on (or rate-answer paused)) (view-note rate-limit))
(clause GH-46@3c57ba63e18c (and in-view github-on paused has-last) (view-lists kept) (branches kept))
(clause GH-46@3c57ba63e18c (and in-view github-on paused (not has-last)) (view-lists no) (branches cannot))

; --- SECURITY.md: Plugins › token-auth, › github ----------------------------------------------------------

(not-modelled TOK-18@e7a55a21bf38 "where a run's token files are and who may read them: a standalone fact")
(clause TOK-55@adc544f68573 in-run (takes-poll no))
(clause TOK-55@adc544f68573 in-view (takes-role no))
(clause TOK-58@c7c27fe49b7e (and in-view gh-kind has-repo (not poll-gh-wrong) kept-fresh) (view-mint reused))
(clause TOK-58@c7c27fe49b7e (and in-view gh-kind has-repo (not poll-gh-wrong) (not kept-fresh)) (view-mint minted))
(not-modelled TOK-59@f7484acfee42 "what an answer holds (a token alone), not whether there is one")
(not-modelled SEC-35@b9da2aa90450 "what an answer to a host request holds (a host name alone), not whether there is one")
(clause GH-22@9b7cc66ef8f1 gh-registered (mount-from run-tokens))
