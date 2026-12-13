; The image build's model (SPEC-27): one session's image, as run.sh checks and builds it, or one
; build by hand (INST-37), as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one session's start (or one `docker build` by hand): the image its tag names
; (whether there is one, whether it was built from the session's build inputs), what else runs on
; the host, the build args, and whether the build, where one runs, fails. "Up to date" is as run.sh
; finds it once it may check (INST-32): another session may just have built the same image.

(sections
  "REQUIREMENTS.md: Installation and running › Image build")

; --- the situation ---------------------------------------------------------------------------------------

(declare-const manual Bool)          ; built by hand with `docker build` (INST-37), not by run.sh
(define-fun runsh () Bool (not manual))
(declare-const group-run Bool)       ; a project group's run (run.sh's)
(declare-const image-exists Bool)    ; an image has the session's tag
(declare-const up-to-date Bool)      ; that image was built from the session's build inputs
(declare-const other-build Bool)     ; another session of the user checks, builds or prunes its image
(declare-const old-in-use Bool)      ; a container, running or stopped, uses the image the tag names (so it is no old image, INST-136)
(declare-const newer-base Bool)      ; a newer base image was published since the tag's image was built
                                     ; (a build that cannot fetch the newest, INST-133, fails: build-fails)
(declare-const build-fails Bool)     ; the build, where one runs, fails
(declare-const other-build-at-end Bool) ; when the session's container ends, another session checks, builds or removes old images

; BUILD_TOOLS: not given, empty, naming recipes only, or naming a tool that is no recipe.
(declare-datatype Tools ((absent) (empty) (recipes) (unknown)))
(declare-const tools Tools)

(assert (=> up-to-date image-exists))
(assert (=> (not image-exists) (not old-in-use)))
(assert (=> manual (and (not group-run) (not other-build) (not other-build-at-end))))  ; run.sh's alone
(assert (=> (= tools unknown) build-fails))                    ; INST-131's failure is a failing build

; Where a build runs: by hand always, by run.sh where the image is not up to date (INST-31, INST-35).
(define-fun rebuilds () Bool (and runsh (not up-to-date)))
(define-fun builds () Bool (or manual rebuilds))
(define-fun built () Bool (and rebuilds (not build-fails)))
; Where the session's container starts (INST-31, INST-35, INST-130), and so later ends.
(define-fun starts () Bool (and runsh (or up-to-date (not build-fails))))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome docker-build (runs skipped) true)
(outcome waits (yes) false)
(outcome container (started none) runsh)
(outcome tag-name (per-project per-group) runsh)
(outcome tag (moved kept) rebuilds)
(outcome old-image (removed kept) (and built image-exists))  ; the image the tag named before
(outcome start-removal (yes) runsh)                          ; old images removed at the session's start
(outcome end-removal (yes deferred) starts)                  ; at its container's end
(outcome base (earlier newest) (and runsh newer-base (or up-to-date (not build-fails))))
(outcome recipe-tools (none named) (and builds (not build-fails)))
(outcome build-result (failed) false)
(outcome exit-status (build-status) false)

; --- Image build -----------------------------------------------------------------------------------------

(clause INST-31@9278ce7bbd28 rebuilds (docker-build runs))
(clause INST-31@9278ce7bbd28 built (container started))
(clause INST-32@8adb6a036d9d (and runsh other-build) (waits yes))
(clause INST-33@2ee5b96c7799 (and runsh (not group-run)) (tag-name per-project))
(clause INST-33@2ee5b96c7799 (and runsh group-run) (tag-name per-group))
(not-modelled INST-132@d26a54f0b47b "a fact across sessions (two tags differ): the model's situation is one session's")
(clause INST-34@c30c4d2e4890 built (tag moved))
(clause INST-46@77a6dd25ebd7 runsh (start-removal yes))
(clause INST-46@77a6dd25ebd7 (and built image-exists (not old-in-use)) (old-image removed))
(clause INST-46@77a6dd25ebd7 (and built image-exists old-in-use) (old-image kept))
(not-modelled INST-136@9b6f77ed9485 "which images are old, not when they are removed (INST-46, INST-137 are)")
(clause INST-137@abc878bd676f (and starts (not other-build-at-end)) (end-removal yes))
(clause INST-137@abc878bd676f (and starts other-build-at-end) (end-removal deferred))
(not-modelled INST-135@e279a952d203 "programs other than a session's run, and which images it may remove, are not the model's situation (one session's start)")
(not-modelled INST-134@076b65b5d4fd "what the build inputs are, not whether they changed (the situation's up-to-date)")
(clause INST-35@00aeb1859b34 (and runsh up-to-date) (docker-build skipped) (container started))
(clause INST-36@a16e0be12fee (and runsh up-to-date newer-base) (base earlier))
(clause INST-133@d10a6aa149e2 built (base newest))
(clause INST-37@670362928382 manual (docker-build runs))
(clause INST-38@5572a27aa1f7 (and builds (or (= tools absent) (= tools empty))) (recipe-tools none))
(clause INST-47@55910c5521a7 (and builds (= tools recipes)) (recipe-tools named))
(clause INST-130@d5b9379c2a09 (and rebuilds build-fails) (container none) (tag kept) (exit-status build-status))
(clause INST-131@f6f775107956 (and builds (= tools unknown)) (build-result failed))
