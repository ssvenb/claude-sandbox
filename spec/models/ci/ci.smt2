; The CI model (SPEC-47): one CI run of the repository, a push's or a pull request event's, and which
; tests and checks it runs, and whether it pushes the host image, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one event (a push to a branch, the default branch included, or a pull request being
; opened, reopened, pushed to or marked ready for review, draft or not) and the files it changes, taken
; as CI-06 and CI-07 (the tests) and CI-15 (the Mermaid check) say. The files are seen through one
; component c (any but the tests across components) with one of its `acceptance/` folders a, and what
; lies elsewhere: other components, the tests across components, the shared test harness, the files of
; no component. One Markdown file m with a Mermaid block stands for every such file.
;
; The auto-merge is apart from the event: one pull request p as it is when CI looks at it, and whether CI
; merges it (CI-24 to CI-27, and CI-28 and CI-29 of SECURITY.md as p-approved and p-fork).

(sections
  "REQUIREMENTS.md: Tests in CI")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((e-push) (e-pr)))
(declare-const event Event)
(declare-const draft Bool)          ; the pull request is a draft
(declare-const into-trunk Bool)     ; the pull request is into the default branch

; What the event changes (CI-06, CI-07).
(declare-const c-code Bool)         ; c's files outside its acceptance/ folders
(declare-const a-kept Bool)         ; a file under c's acceptance/ folder a, which is still there after it
(declare-const acc-other Bool)      ; a file under another acceptance/ folder, or under one it removes
(declare-const o-code Bool)         ; another component's files outside its acceptance/ folders
(declare-const t-code Bool)         ; the tests across components' (tests/) outside acceptance/ and the harness
(declare-const harness Bool)        ; the shared test harness in tests/ (tests/support/, tests/stubs/)
(declare-const conftest Bool)       ; the root conftest.py (no component's)
(declare-const pins Bool)           ; pyproject.toml, uv.lock (no component's)
(declare-const tests-wf Bool)       ; .github/workflows/tests.yml (no component's)
(declare-const other-nocomp Bool)   ; any other file of no component (run.sh, examples/, spec/, lab/, Dockerfile, …)
(declare-const ci-programs Bool)    ; .github/ci.py or .github/host_image.py, files of no component (CI-45)
(declare-const pas Bool)            ; a file under plugins/, agents/ or src/services/, their tests included
(declare-const dep Bool)            ; a component c's tests depend on is among those it changes
(declare-const trace-broken Bool)  ; a broken trace between research/, lab/ and the requirements (CI-23's cases)
(declare-const lint-finding Bool)   ; a lint rule finds something in the repository's Python code outside lab/
(declare-const m-changed Bool)      ; m is among the Markdown files it changes and leaves in place (CI-15)
(declare-const m-readme Bool)       ; m is a model's README.md under spec/models/
(declare-const mermaid-wf Bool)     ; it changes the Mermaid check's workflow
(declare-const m-bad Bool)          ; a Mermaid block of m does not parse or has a `;` in a transition label

; The image CI pushes to the container registry (CI-32 to CI-37, CI-40 to CI-44): the host image, or in the same way the web server's (CI-46).
(declare-datatype Inputs ((i-same) (i-changed) (i-unknown)))
(declare-const inputs Inputs)       ; what it is built from, against the image `main` names (CI-41); unknown: its label cannot be read (CI-42)
(declare-const to-trunk Bool)       ; the push is to the default branch
(declare-const checks-ok Bool)      ; no test, lint, trace or model check of the event failed or was cut short
(declare-const foreign Bool)        ; the image, once built, holds an agent's program or what may not be passed on (CI-43)
(declare-const image-fails Bool)    ; building the image, pushing it or moving its tag `main` fails, where CI comes to it
(declare-const still-head Bool)     ; the pushed commit is still the default branch's head once its image is pushed

; The pull request p the auto-merge looks at.
(declare-const p-into-trunk Bool)         ; its base is the default branch
(declare-const p-ready Bool)              ; it is open and not a draft
(declare-const p-only-plugins Bool)       ; it changes only files under plugins/ (CI-25)
(declare-const p-approved Bool)           ; its head commit has an approval that counts (CI-28)
(declare-const p-changes-requested Bool)  ; a reviewer's latest review requests changes
(declare-const p-green Bool)              ; its CI is green (CI-26)
(declare-const p-fork Bool)               ; its head branch is in another repository (CI-29)
(declare-const p-moved Bool)              ; its head is no longer the commit CI checked
(declare-const p-refused Bool)            ; GitHub refuses the merge (a conflict, the branch protection)

(define-fun p-qualifies () Bool
  (and p-into-trunk p-ready p-only-plugins p-approved (not p-changes-requested) p-green (not p-fork) (not p-moved)))
(define-fun push () Bool (= event e-push))
(define-fun pr () Bool (= event e-pr))
(define-fun ready () Bool (and pr (not draft)))
(define-fun any-code () Bool (or c-code o-code t-code harness))      ; a component's files outside acceptance/
(define-fun nocomp () Bool (or conftest pins tests-wf other-nocomp))  ; a file of no component
(define-fun acc () Bool (or a-kept acc-other))
(define-fun only-acceptance () Bool (and (not any-code) (not nocomp)))  ; every file it changes, none included
(define-fun shared () Bool (or conftest harness pins tests-wf))
(define-fun c-changed () Bool (or c-code a-kept))
(define-fun m-checked () Bool (and (not draft) (or m-changed (and mermaid-wf m-readme))))

(assert (=> draft pr))
(assert (=> into-trunk pr))
(assert (=> to-trunk push))
(assert (=> ci-programs other-nocomp))
(define-fun whole-unit () Bool (and to-trunk (not (= inputs i-same))))  ; an image would be built: every unit test first (CI-44)
(define-fun image-due () Bool (and to-trunk checks-ok (not (= inputs i-same))))  ; CI comes to build it
(assert (=> checks-ok (and (not lint-finding) (not trace-broken))))
(assert (=> pas (or c-code a-kept acc-other o-code)))   ; files of a plugin, an agent or the services layer
(assert (=> dep (or o-code t-code harness acc-other)))   ; another component it changes

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome c-unit (runs none) true)                  ; c's unit tests
(outcome cross-unit (runs none) true)              ; the unit tests across components (tests/unit/)
(outcome c-integration (runs none) (or push draft (and ready (or c-changed dep shared))))
(outcome a-acceptance (runs none) (or push draft (and ready (or c-changed dep shared))))  ; folder a's tests
(outcome x-integration (runs none) (or push draft (and ready into-trunk pas)))  ; the image's tests
(outcome cross-integration (runs none) (or push draft (and ready (or ci-programs (and into-trunk pas)))))  ; the integration and acceptance tests across components
(outcome lint (runs) true)
(outcome lint-check (failed) lint-finding)
(outcome trace (runs) true)                ; the trace check between research/, lab/ and the requirements
(outcome trace-check (failed passed) true)
(outcome m-parse (runs none) (or m-checked draft))                  ; m's Mermaid blocks parsed
(outcome mermaid-check (failed) (and m-checked m-bad))
(outcome image (pushed none) (not (and image-due image-fails (not foreign))))  ; the host image under its commit; open where a step fails: the push may be done by then
(outcome main-tag (moved stays) true)              ; the registry's tag `main`
(outcome image-check (failed) (and image-due (or image-fails foreign)))
(outcome auto-merge (merged left) true)            ; what CI does with p

; --- REQUIREMENTS.md: Tests in CI ---------------------------------------------------------------------

(not-modelled CI-01@4a9f9629cf89 "the tests' layout: a standalone fact, cannot conflict")
(not-modelled CI-02@30848788eed9 "the tests' layout: a standalone fact, cannot conflict")
(not-modelled CI-06@af78da824374 "what a push changes: the situation's change variables, no outcome")
(not-modelled CI-07@897ca60a97dc "what a pull request changes: the situation's change variables, no outcome")

; On a push.
(clause CI-03@23299eec2618 (and push c-code) (c-unit runs))
(clause CI-03@23299eec2618 (and push any-code) (cross-unit runs))
(clause CI-08@fed4b0438388 (and push (not harness) (not conftest) (not c-code) (not whole-unit)) (c-unit none))
(clause CI-18@bd365583aecb (and push (or pins tests-wf other-nocomp)) (cross-unit runs))
(clause CI-17@353c934319b4 (and push (or harness conftest)) (c-unit runs) (cross-unit runs))
(clause CI-09@89ad1eee8d24 (and push only-acceptance (not whole-unit)) (c-unit none) (cross-unit none))
(clause CI-04@0c87a5789e53 (and push a-kept) (a-acceptance runs))
(clause CI-10@654e33310e91 push (c-integration none) (x-integration none) (cross-integration none))
(clause CI-10@654e33310e91 (and push (not a-kept)) (a-acceptance none))

; On a pull request event.
(clause CI-05@f398fba24a26 (and ready (or c-changed dep)) (c-integration runs) (a-acceptance runs))
(clause CI-05@f398fba24a26 ready (c-unit runs) (cross-unit runs))
(not-modelled CI-20@3fa651121792 "what the image's tests and the tests across components depend on off the default branch: the situation's dep variable, no outcome")
(clause CI-21@7a8a0aab23a3 (and ready into-trunk pas) (x-integration runs) (cross-integration runs))
(clause CI-12@2deceda33856 (and ready shared) (c-integration runs) (a-acceptance runs))
(clause CI-45@2855f46f64c9 (and ready ci-programs) (cross-integration runs))
(clause CI-11@277ff357c5d1 draft (c-unit none) (cross-unit none) (c-integration none) (a-acceptance none) (x-integration none) (cross-integration none))

; On every event.
(not-modelled CI-22@1c10d7ff616f "lab/ holds no component's tests: a standalone fact of the layout, its files are other-nocomp for CI-18, read only by the trace check (CI-23)")
(clause CI-13@d14c947f7166 true (lint runs))
(clause CI-13@d14c947f7166 lint-finding (lint-check failed))
(clause CI-23@2dad50bea67a true (trace runs))
(clause CI-23@2dad50bea67a trace-broken (trace-check failed))
(clause CI-23@2dad50bea67a (not trace-broken) (trace-check passed))
(clause CI-14@e7ac560a91eb (and (not draft) m-changed) (m-parse runs))
(clause CI-14@e7ac560a91eb draft (m-parse none))
(clause CI-14@e7ac560a91eb (and (not draft) m-changed m-bad) (mermaid-check failed))
(not-modelled CI-15@6e6b190a76ad "what a push changes for the Mermaid check: the situation's m-changed, no outcome")
(clause CI-16@98bb4df7c301 (and (not draft) mermaid-wf m-readme) (m-parse runs))
(clause CI-16@98bb4df7c301 (and (not draft) mermaid-wf m-readme m-bad) (mermaid-check failed))
(not-modelled CI-19@9dff16a5b402 "which of two runs goes on: the model is one run, its event's outcomes hold for the run left going")

; The host image for the container registry.
(clause CI-32@ff57f05155dc (and to-trunk checks-ok (= inputs i-changed) (not image-fails) (not foreign)) (image pushed))
(not-modelled CI-40@d66bd3315385 "what the digest is made of: the situation's inputs, no outcome")
(clause CI-41@254c91425401 (and to-trunk (= inputs i-same)) (image none) (main-tag stays))
(clause CI-42@a3b162f9214f (and to-trunk checks-ok (= inputs i-unknown) (not image-fails) (not foreign)) (image pushed))
(clause CI-33@c4b1ac41693f (and image-due (not image-fails) (not foreign) still-head) (main-tag moved))
(clause CI-33@c4b1ac41693f (and image-due (not image-fails) (not foreign) (not still-head)) (main-tag stays))
(clause CI-34@4f8cdcc8fcf4 (and to-trunk (not checks-ok)) (image none) (main-tag stays))
(clause CI-35@1e8dc2ec0662 (and image-due image-fails) (main-tag stays) (image-check failed))
(clause CI-36@701a9ea77556 (not to-trunk) (image none) (main-tag stays))
(not-modelled CI-37@53072dd47d21 "which images are never pushed: a standalone fact, the model's image is one of the two that are")
(not-modelled CI-46@64c87a5c2d8e "the web server's image goes by the same rules, by itself: the model's image, its inputs and its tag stand for either")
(clause CI-43@bb0055ac08c2 (and image-due foreign) (image none) (main-tag stays) (image-check failed))
(clause CI-44@ab7a20949c07 whole-unit (c-unit runs) (cross-unit runs))

; The auto-merge.
(clause CI-24@4c3ceff2213d (and p-qualifies (not p-refused)) (auto-merge merged))
(not-modelled CI-25@9fab070936f6 "when a pull request changes only files under plugins/: the situation's p-only-plugins, no outcome")
(not-modelled CI-26@fd46fa3bc8d9 "when a pull request's CI is green: the situation's p-green, no outcome")
(clause CI-27@697e5e814f30 (or (not p-qualifies) p-refused) (auto-merge left))
