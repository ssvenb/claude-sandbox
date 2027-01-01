; The CI model: one CI run of the repository, a push's or a pull request event's, and which
; tests and checks it runs, whether it pushes an image and whether it makes a release, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one event (a push to a branch, the default branch included, or a pull request being
; opened, reopened, pushed to or marked ready for review, draft or not) and the files it changes, taken
; as CI-06 and CI-07 (the tests) and CI-15 (the Mermaid check) say. The files are seen through one
; component c (any, `.github/` and `examples/` among them, but the tests across components) with one of its `acceptance/` folders a, and what
; lies elsewhere: other components, the tests across components, the shared test harness, the files of
; no component. One Markdown file m with a Mermaid block stands for every such file.
;
; The auto-merge is apart from the event: one pull request p as it is when CI looks at it, and whether CI
; merges it or, for now, waits (CI-24 to CI-27, and CI-28 and CI-29 of SECURITY.md as p-approved and p-fork).

(sections
  "REQUIREMENTS.md: Tests in CI")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((e-push) (e-pr) (e-weekly)))   ; e-weekly: the weekly build of the images (CI-47)
(declare-const event Event)
(declare-const draft Bool)          ; the pull request is a draft

; What the event changes (CI-06, CI-07).
(declare-const c-code Bool)         ; c's files outside its acceptance/ folders and its spec/
(declare-const a-kept Bool)         ; a file under c's acceptance/ folder a, which is still there after it
(declare-const acc-other Bool)      ; a file under another acceptance/ folder, or under one it removes
(declare-const o-code Bool)         ; another component's files outside its acceptance/ folders
(declare-const c-is-ci Bool)        ; c is `.github/`, built on every other component, and nothing on it (CMP-22)
(declare-const ci-code Bool)        ; `.github/`'s files outside its acceptance/ folders and its spec/, the workflows among them
(declare-const only-apart Bool)        ; every file it changes lies under `.github/` or `examples/`
(declare-const only-apart-or-md Bool)  ; every file it changes lies under `.github/` or `examples/` or is a Markdown file (CI-60)
(declare-const c-is-ex Bool)        ; c is `examples/`, built on every component but `.github/`, and none but that on it (CMP-22)
(assert (not (and c-is-ci c-is-ex)))
(declare-const c-spec Bool)         ; a file of c's spec/
(declare-const root-spec Bool)      ; a file of the root's spec/
(declare-const check-code Bool)     ; the model check's code or its tests (spec/check.py, spec/tests/)
(declare-const spec-bad Bool)       ; the model check or its tests, where they run, fail (SPEC-11)
(declare-const t-code Bool)         ; the tests across components' (tests/) outside acceptance/ and the harness
(declare-const harness Bool)        ; the shared test harness in tests/ (tests/support/, tests/stubs/)
(declare-const conftest Bool)       ; the root conftest.py (no component's)
(declare-const pins Bool)           ; pyproject.toml, uv.lock (no component's)
(declare-const other-nocomp Bool)   ; any other file of no component that is no Markdown file (Dockerfile, a script in lab/, …)
(declare-const root-md Bool)        ; a Markdown file of no component, under no acceptance/ folder and not in the harness (CLAUDE.md, README.md, spec/REQUIREMENTS.md, …)
(declare-const dep Bool)            ; it changes a component that c is built on (CI-53, CI-55)
(declare-const core Bool)           ; it changes a component under src/ that another than .github/ and examples/ is built on, or a file of the root's that is neither Markdown nor of its spec/ (CI-54)
(declare-const arch-broken Bool)    ; a check of the architecture finds something (CI-52)
(declare-const trace-broken Bool)  ; a broken trace between research/, lab/ and the requirements (CI-23's cases)
(declare-const lint-finding Bool)   ; a lint rule finds something in the repository's Python code outside lab/
(declare-const lint-files Bool)     ; it changes what the lint check reads: a Python file outside lab/, pyproject.toml or uv.lock (CI-13)
(declare-const trace-files Bool)    ; it changes what the trace check reads, or its program (CI-23)
(declare-const m-changed Bool)      ; m is among the Markdown files it changes and leaves in place (CI-15)
(declare-const m-readme Bool)       ; m is a model's README.md under spec/models/
(declare-const mermaid-wf Bool)     ; it changes the Mermaid check's workflow
(declare-const m-bad Bool)          ; a Mermaid block of m does not parse or has a `;` in a transition label

; The image CI pushes to the container registry (CI-32, CI-33, CI-35 to CI-37, CI-40 to CI-43): one of the three of STK-38, or in the same way the web server's (CI-46).
(declare-datatype Inputs ((i-same) (i-changed) (i-unknown)))
(declare-const inputs Inputs)       ; what it is built from, against the image `main` names (CI-41); unknown: its label cannot be read (CI-42)
(declare-const newer-packages Bool) ; the weekly build: a package has another version than in the image `main` names
(declare-const lookup-fails Bool)   ; a push to another branch than the default one: which runs of its branch finished cannot be looked up, so the run takes nothing as changed (CI-06, CI-15)
(declare-const to-trunk Bool)       ; the push is to the default branch
(declare-const units-ok Bool)       ; the weekly build: every unit test has succeeded (CI-47)
(declare-const foreign Bool)        ; the image, once built, holds an agent's program or what may not be passed on (CI-43)
(declare-const image-fails Bool)    ; building the image, pushing it or moving its tag `main` fails, where CI comes to it
(declare-const still-head Bool)     ; the pushed commit is still the default branch's head once its image is pushed

; The release (CI-49, CI-50, CI-56, CI-62), once the four images are done.
(declare-const others-ok Bool)       ; each of the three other images was pushed and its tag `main` moved, or needed neither
(declare-const v-by-hand Bool)       ; there is no last release, or VERSION is ahead of it
(declare-const v-shared Bool)        ; a file of CI-63 differs between the last release's commit and this one
(declare-const v-differs Bool)       ; an image that `main` names is not the one at the last release's tag X.Y, or the host's part differs
(declare-const release-fails Bool)   ; a step of the release fails, or an image cannot be fetched without a login

; The pull request p the auto-merge looks at.
(declare-const p-into-trunk Bool)         ; its base is the default branch
(declare-const p-ready Bool)              ; it is open and not a draft
(declare-const p-merges-itself Bool)       ; it changes only files under plugins/ and web/ (CI-25)
(declare-const p-approved Bool)           ; its head commit has an approval that counts (CI-28)
(declare-const p-changes-requested Bool)  ; a reviewer's latest review requests changes
(declare-const p-green Bool)              ; its CI is green (CI-26)
(declare-const p-fork Bool)               ; its head branch is in another repository (CI-29)
(declare-const p-moved Bool)              ; its head is no longer the commit CI checked
(declare-const p-refused Bool)            ; GitHub refuses the merge (a conflict, the branch protection)
(declare-const p-waits Bool)              ; it came to meet the conditions only by a push to the default branch, and neither its CI nor a review of it has finished since (CI-24)

(define-fun p-qualifies () Bool
  (and p-into-trunk p-ready p-merges-itself p-approved (not p-changes-requested) p-green (not p-fork) (not p-moved)))
(define-fun push () Bool (= event e-push))
(define-fun weekly () Bool (= event e-weekly))
(define-fun branch-push () Bool (and push (not to-trunk)))   ; a push to another branch than the default one
(define-fun checked () Bool (not (or weekly to-trunk)))      ; an event with the checks beside the tests
(define-fun lint-due () Bool (and checked lint-files))
(define-fun trace-due () Bool (and checked trace-files))
(define-fun pr () Bool (= event e-pr))
(define-fun ready () Bool (and pr (not draft)))
(define-fun any-code () Bool (or c-code o-code t-code harness))      ; a component's files outside acceptance/
(define-fun nocomp () Bool (or conftest pins other-nocomp))  ; a file of no component that is no Markdown file
(define-fun acc () Bool (or a-kept acc-other))
(define-fun only-acceptance () Bool (and (not any-code) (not nocomp) (not c-spec)))  ; every file it changes, root-md aside, none included (CI-09)
(define-fun shared () Bool (or conftest harness pins))
(define-fun spec-tests-due () Bool (and (or branch-push ready) (or check-code pins)))
(define-fun spec-due () Bool (or spec-tests-due (and (or branch-push ready) (or c-spec root-spec))))   ; c's spec/ is checked (SPEC-10)
(define-fun c-changed () Bool (or c-code a-kept))
(define-fun m-checked () Bool (and (not draft) (not to-trunk) (or m-changed (and mermaid-wf m-readme))))

(assert (=> draft pr))
(assert (=> to-trunk push))
(define-fun image-due () Bool (or (and to-trunk (not (= inputs i-same))) (and weekly units-ok (or newer-packages (not (= inputs i-same))))))  ; CI comes to build it and to push it
(assert (=> units-ok weekly))
(define-fun release-ready () Bool (and (or to-trunk (and weekly units-ok)) (not (and image-due (or image-fails foreign))) others-ok still-head))
(define-fun release-worth () Bool (or v-by-hand v-shared v-differs))
(assert (=> (and release-ready image-due (not v-by-hand)) v-differs))   ; `main` has moved to an image that no release has
(assert (=> p-waits (and p-qualifies (not p-refused))))   ; GitHub is not asked yet
(assert (=> weekly (not (or c-code a-kept acc-other o-code t-code harness conftest pins other-nocomp root-md only-apart-or-md m-changed mermaid-wf ci-code only-apart c-spec root-spec check-code arch-broken))))
(assert (=> lookup-fails (and branch-push (not (or c-code a-kept acc-other o-code t-code harness conftest pins other-nocomp root-md only-apart-or-md m-changed mermaid-wf ci-code only-apart c-spec root-spec check-code)))))
(assert (=> (or lint-files trace-files) (not (or weekly lookup-fails))))
(assert (=> (or pins conftest) lint-files))
(assert (=> newer-packages weekly))
(assert (=> dep o-code))   ; another component it changes
(assert (=> ci-code (ite c-is-ci c-code o-code)))
(assert (=> (and c-is-ci c-code) ci-code))
(assert (=> mermaid-wf ci-code))
(assert (=> (and c-is-ci o-code) dep))
(assert (=> check-code other-nocomp))
(assert (=> root-spec (or other-nocomp root-md)))   ; the root's spec/ is of no component
; Of .github/ and examples/ alone: nothing of another component, of none or of the harness.
(define-fun c-apart () Bool (or c-is-ci c-is-ex))
(define-fun c-touched () Bool (or c-code a-kept c-spec))
(assert (=> only-apart (not (or t-code nocomp root-md harness core))))
(assert (=> only-apart only-apart-or-md))
(assert (=> only-apart-or-md (not nocomp)))
(assert (=> (and only-apart (not c-apart)) (not (or c-touched dep))))
(assert (=> (and only-apart c-is-ex) (= o-code ci-code)))   ; the other of the two
(assert (=> (or shared t-code) core))
(assert (=> core (or c-code o-code t-code nocomp shared)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome choice (failed) lookup-fails)             ; the tests' run itself, where it cannot tell what it is to test
(outcome m-choice (failed) lookup-fails)           ; the Mermaid check's, in the same way
(outcome c-unit (runs none) true)                  ; c's unit tests
(outcome cross-unit (runs none) (or pr to-trunk shared (and push (or nocomp only-acceptance))))  ; the unit tests across components (tests/unit/)
(outcome c-integration (runs none) (not weekly))
(outcome a-acceptance (runs none) (not weekly))  ; folder a's tests
(outcome x-integration (runs none) (not weekly))           ; the image's tests
(outcome cross-integration (runs none) (not weekly))       ; the integration and acceptance tests across components, tests/real/ among them
(outcome arch-check (runs none) (not weekly))                 ; the checks of the architecture
(outcome arch-result (failed) (and checked arch-broken))
(outcome lint (runs none) (not weekly))
(outcome lint-check (failed) (and lint-due lint-finding))
(outcome trace (runs none) (not weekly))              ; the trace check between research/, lab/ and the requirements
(outcome trace-check (failed passed) trace-due)
(outcome m-parse (runs none) (or m-checked draft to-trunk))                ; m's Mermaid blocks parsed
(outcome mermaid-check (failed) (and m-checked m-bad))
(outcome image (pushed none) (not (and image-due image-fails (not foreign))))  ; the image under its commit; open where a step fails: the push may be done by then
(outcome main-tag (moved stays) true)              ; the registry's tag `main`
(outcome image-check (failed) (and image-due (or image-fails foreign)))
(outcome release (made none) (not (and release-ready release-worth release-fails)))   ; open where a step fails: the GitHub release may be there by then
(outcome version (by-hand minor bugfix) (and release-ready release-worth))              ; the next release's: VERSION's, the last one's next minor, its next bugfix
(outcome release-check (failed) (and release-ready release-worth release-fails))
(outcome model-check (runs none) (not weekly))     ; the model check of c's spec/
(outcome spec-tests (runs none) (not weekly))      ; the model check's own tests
(outcome spec-result (failed) (and spec-due spec-bad))
(outcome commands (runs none) true)                ; the check of the programs that the containers start (SVC-52)
(outcome merge-run (none) to-trunk)                ; a run of the auto-merge that the event starts
(outcome auto-merge (merged left waits) true)      ; what CI does with p

; --- REQUIREMENTS.md: Tests in CI ---------------------------------------------------------------------

; What a push changes is the situation's change variables.
(clause CI-06@619c7beb4b5e lookup-fails (choice failed) (c-unit none) (cross-unit none) (a-acceptance none))
(not-modelled CI-07@897ca60a97dc "what a pull request changes: the situation's change variables, no outcome")

; On a push.
(clause CI-03@46e1ab931456 (and branch-push c-code) (c-unit runs))
(clause CI-08@0630cc56fe9a (and push (not harness) (not conftest) (not c-code)) (c-unit none))
(clause CI-18@3df21a2b5371 (and branch-push (or pins other-nocomp)) (cross-unit runs))
(clause CI-17@3b855b55e4ca (and branch-push (or harness conftest)) (c-unit runs) (cross-unit runs))
(clause CI-09@fa8e5b140902 (and push only-acceptance) (c-unit none) (cross-unit none))
(clause CI-10@68d711231b55 push (c-integration none) (a-acceptance none) (x-integration none) (cross-integration none))

; On a pull request event.
(define-fun built-on-changed () Bool (and dep (not c-apart)))   ; .github/ and examples/ are not tested for what they are built on (CI-05)
(clause CI-05@82b0915d0f41 (and ready (or c-changed built-on-changed)) (c-unit runs) (c-integration runs) (a-acceptance runs))
(clause CI-05@82b0915d0f41 (and ready (not (or c-changed built-on-changed shared))) (c-unit none) (c-integration none) (a-acceptance none))
(clause CI-60@5406591390ed (and ready (not only-apart-or-md)) (commands runs))
(clause CI-60@5406591390ed (not (and ready (not only-apart-or-md))) (commands none))
(not-modelled CI-58@2858e53a0236 "how CI learns of the components, and whom it names: a standalone fact of its files, cannot conflict")
(clause CI-12@d3d4bea091c9 (and ready shared) (c-unit runs) (c-integration runs) (a-acceptance runs))
(clause CI-52@1b5eaf028f9d checked (arch-check runs))
(clause CI-52@1b5eaf028f9d (and checked arch-broken) (arch-result failed))
(not-modelled CI-53@46e2f38602b2 "what is built on what: the situation's dep, no outcome")
(clause CI-54@96ee13cce174 (and ready core) (cross-unit runs) (x-integration runs) (cross-integration runs))
(clause CI-54@96ee13cce174 (and ready (not core)) (cross-unit none) (x-integration none) (cross-integration none))
(not-modelled CI-55@1d5f04ad91e5 "which change of a service counts for what is built on it: the situation's dep, no outcome")
(clause CI-11@c005892fa969 draft (c-unit none) (cross-unit none) (c-integration none) (a-acceptance none) (x-integration none) (cross-integration none))

; The checks beside the tests.
(not-modelled CI-22@d130501a5444 "lab/ holds no component's tests: a standalone fact of the layout, its files are other-nocomp or root-md for CI-18, read only by the trace check (CI-23)")
(clause CI-13@94d7eb6f9d70 lint-due (lint runs))
(clause CI-13@94d7eb6f9d70 (not (or lint-due weekly)) (lint none))
(clause CI-13@94d7eb6f9d70 (and lint-due lint-finding) (lint-check failed))
(clause CI-23@97cf965e0970 trace-due (trace runs))
(clause CI-23@97cf965e0970 (not (or trace-due weekly)) (trace none))
(clause CI-23@97cf965e0970 (and trace-due trace-broken) (trace-check failed))
(clause CI-23@97cf965e0970 (and trace-due (not trace-broken)) (trace-check passed))
(clause CI-14@620387254596 (and (not draft) (not to-trunk) m-changed) (m-parse runs))
(clause CI-14@620387254596 draft (m-parse none))
(clause CI-14@620387254596 (and (not draft) (not to-trunk) m-changed m-bad) (mermaid-check failed))
(clause CI-15@958da5a77848 lookup-fails (m-choice failed) (m-parse none))   ; what a push changes for the Mermaid check is m-changed
(clause CI-16@94664232edb1 (and (not draft) (not to-trunk) mermaid-wf m-readme) (m-parse runs))
(clause CI-16@94664232edb1 (and (not draft) (not to-trunk) mermaid-wf m-readme m-bad) (mermaid-check failed))
; The model check.
(clause SPEC-10@23d588a616b6 spec-due (model-check runs))
(clause SPEC-10@23d588a616b6 (and (not weekly) (not spec-due)) (model-check none))
(clause SPEC-10@23d588a616b6 spec-tests-due (spec-tests runs))
(clause SPEC-10@23d588a616b6 (and (not weekly) (not spec-tests-due)) (spec-tests none))
(clause SPEC-11@6da651391831 (and spec-due spec-bad) (spec-result failed))
(not-modelled CI-19@9dff16a5b402 "which of two runs goes on: the model is one run, its event's outcomes hold for the run left going")

; A push to the default branch: nothing but the images and the release.
(clause CI-57@8dc08f8a9fbc to-trunk (c-unit none) (cross-unit none) (c-integration none) (a-acceptance none) (x-integration none) (cross-integration none)
  (lint none) (trace none) (arch-check none) (model-check none) (spec-tests none) (m-parse none) (merge-run none))

; An image for the container registry.
(clause CI-32@b847f5019789 (and to-trunk (= inputs i-changed) (not image-fails) (not foreign)) (image pushed))
(not-modelled CI-40@c399b065e892 "what the digest is made of: the situation's inputs, no outcome")
(clause CI-41@aec366dfc802 (and to-trunk (= inputs i-same)) (image none) (main-tag stays))
(clause CI-42@c432972404e8 (and to-trunk (= inputs i-unknown) (not image-fails) (not foreign)) (image pushed))
(clause CI-33@a77006f0b789 (and image-due (not image-fails) (not foreign) still-head) (main-tag moved))
(clause CI-33@a77006f0b789 (and image-due (not image-fails) (not foreign) (not still-head)) (main-tag stays))
(clause CI-35@1e8dc2ec0662 (and to-trunk image-due image-fails) (main-tag stays) (image-check failed))
(clause CI-36@79fe2ada3927 (not (or to-trunk weekly)) (image none) (main-tag stays) (release none))
(not-modelled CI-37@67becdae8d00 "which images are never pushed: a standalone fact, the model's image is one of the four that are")
(not-modelled CI-46@48f959df5d9b "the web server's image goes by the same rules, by itself: the model's image, its inputs and its tag stand for any of the four")
(clause CI-47@386042262a6e weekly (c-unit runs) (cross-unit runs))
(clause CI-47@386042262a6e (and weekly image-due (not image-fails) (not foreign)) (image pushed))
(clause CI-47@386042262a6e (and weekly (not image-due)) (image none) (main-tag stays))
(clause CI-48@b08fc1dd0088 (and weekly image-due image-fails) (main-tag stays) (image-check failed))
(clause CI-49@247babb6b3e3 (and release-ready release-worth (not release-fails)) (release made))
(clause CI-56@7ad4b2223fde (and (or to-trunk weekly) (not release-ready)) (release none))
(clause CI-50@2b972f213b69 (and release-ready release-worth release-fails) (release-check failed))
(clause CI-62@4ef0b4eaf9cd (and release-ready v-by-hand) (version by-hand))
(clause CI-62@4ef0b4eaf9cd (and release-ready (not v-by-hand) v-shared) (version minor))
(clause CI-62@4ef0b4eaf9cd (and release-ready (not v-by-hand) (not v-shared) v-differs) (version bugfix))
(clause CI-62@4ef0b4eaf9cd (and release-ready (not release-worth)) (release none))
(not-modelled CI-63@171d705024ae "which files the host and the containers share: the situation's v-shared, no outcome")
(clause CI-43@aceb1483ade2 (and image-due foreign) (image none) (main-tag stays) (image-check failed))

; The auto-merge.
(clause CI-24@56f82d90f94e (and p-qualifies (not p-refused) (not p-waits)) (auto-merge merged))
(clause CI-24@56f82d90f94e p-waits (auto-merge waits))
(not-modelled CI-25@cba81f944624 "when a pull request changes only files under plugins/ and web/: the situation's p-merges-itself, no outcome")
(not-modelled CI-26@e30428f2e0ed "when a pull request's CI is green: the situation's p-green, no outcome")
(clause CI-27@697e5e814f30 (or (not p-qualifies) p-refused) (auto-merge left))
