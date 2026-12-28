; The part of the model `tokens` of before step 6.1 that is `plugins/github`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Plugins › github"
  "SECURITY.md: Plugins › github")

; --- the situation: the configuration --------------------------------------------------------------------

; A run (with a role), or a project's configuration without a role (its view's).
(declare-datatype Ctx ((run) (view)))
(declare-const ctx Ctx)
(define-fun in-run () Bool (= ctx run))
(define-fun in-view () Bool (= ctx view))
(declare-const has-repo Bool)    ; the configuration has a repo (REPO_URL); a project group's run has one only where started on a project
(declare-const on-github Bool)   ; that repo is on GitHub, the App's host
(declare-const https Bool)       ; that repo's URL is an https one
(declare-const granted-write Bool) ; the run's github-token is granted write on some permission
(declare-const github-on Bool)   ; the plugin that has the run's tokens and lists the forge is enabled for the project's group
(declare-const api-error Bool)   ; view: GitHub answers the github plugin's sources with an error, or not at all
(declare-const rate-answer Bool) ; view: that error says that a rate limit is exceeded
(declare-const paused Bool)      ; view: an earlier call of the same job worker got such an answer, and its time has not passed
(declare-const has-last Bool)    ; view: the polling service keeps a last result of the source
(declare-const pulls-earlier Bool)  ; view: pulls' job worker has an earlier result
(declare-const pulls-changed Bool)  ; view: one of the two lists changed since that result was asked for
(declare-const pulls-old Bool)      ; view: 5 minutes or more have passed since it was asked for
(assert (=> (not has-repo) (and (not on-github) (not https))))
(declare-const gh-kind Bool)   ; the configuration has a github-app token entry
(define-fun gh-registered () Bool (and in-run github-on gh-kind))   ; the run's credentials of that kind, another plugin's
(declare-const stops Bool)   ; something stops the run at its start
(declare-const gh-ok Bool)   ; the token interface answers its token
(define-fun view-token () Bool (and in-view has-repo gh-ok))     ; the view's github-token
(define-fun mounted () Bool (and gh-registered (not stops)))     ; the run has its GitHub tokens
(assert (=> api-error (and view-token (not paused))))   ; a paused source asks nothing, so nothing answers
(assert (=> rate-answer api-error))
(assert (=> paused view-token))
(assert (=> (or pulls-changed pulls-old) pulls-earlier))
(define-fun gh-answers () Bool (and view-token (not api-error) (not paused)))

; --- the situation: a forge operation the github plugin provides -----------------------------------

; The polling service runs it for a driver in the project's configuration without a
; role, where the plugin that provides it is enabled for the project's group.
(declare-datatype Op ((op-none) (op-create) (op-merge)))
(declare-const op Op)
(define-fun forge () Bool (not (= op op-none)))
(assert (=> forge (and in-view github-on)))
(declare-const br-on-repo Bool)    ; forge.create-branch: the repo has a branch `name` already
(declare-const pr-base-ok Bool)    ; forge.merge: the pull request's base is `base`
(declare-const pr-merged Bool)     ; it is merged already
(declare-const pr-closed Bool)     ; it is closed without being merged
(declare-const pr-draft Bool)      ; it is a draft
(declare-const pr-ci-pass Bool)    ; its CI passes on its head commit
(declare-const pr-approved Bool)   ; an approving review, no reviewer whose latest review requests changes
(declare-const gh-refuses Bool)    ; GitHub refuses or does not answer what the operation asks
(assert (=> pr-merged (and (not pr-closed) (not pr-draft))))
(assert (=> (not (= op op-create)) (not br-on-repo)))
(assert (=> (not (= op op-merge)) (and (not pr-base-ok) (not pr-merged) (not pr-closed) (not pr-draft) (not pr-ci-pass) (not pr-approved))))
(assert (=> (not forge) (not gh-refuses)))
(define-fun forge-can () Bool (and has-repo on-github gh-ok))      ; GitHub is asked at all
(define-fun forge-answered () Bool (and forge forge-can (not gh-refuses)))
(define-fun merge-bad () Bool
  (or (not pr-base-ok) (and (not pr-merged) (or pr-closed pr-draft (not pr-ci-pass) (not pr-approved)))))
; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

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
(outcome provides (forge-ops) false)       ; the github plugin provides forge.create-branch and forge.merge
(outcome forge-result (created existed merged already failed) forge)
(outcome forge-asks (nothing) false)       ; the operation asks GitHub nothing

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
; --- SECURITY.md: the token types' plugins ----------------------------------------------------------

(clause GH-22@9b7cc66ef8f1 gh-registered (mount-from run-tokens))

; What holds in each situation of this part.
(assert (=> gh-ok gh-kind))
(assert (=> (and gh-ok has-repo) on-github))   ; the App's host is GitHub
(assert (=> granted-write gh-kind))
