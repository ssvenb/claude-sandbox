; The part of the model `workspace` of before step 6.1 that is `plugins/project-setup`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Plugins › project-setup")
; --- the situation: what a plugin is switched on for ------------------------------------------------------------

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

; Where project-setup stops the run: PS-05, PS-10.
(define-fun ps-stops () Bool (and ps (or (= node n-bad) lists-bad (and npm-listed (= node n-unset)))))
(define-fun ps-on () Bool (and ps (not ps-stops)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) ----------------------------------------------------------

(outcome startup (stops) false)                         ; the run stops with an error message

(outcome node-on-path (project-node none-of-its-own) ps-on) ; the Node project-setup puts on the agent's PATH
(outcome tools (all listed) ps-on)                      ; which recipes are built in
(outcome packages (installed) false)                    ; the packages of .apt, .npm, .pip
(outcome built-at (image-build) false)                  ; when the tools are built in
(outcome image-build (fails) false)                     ; the image build
(outcome setup-run (in-order-every-boot) false)         ; how the setup commands run
(outcome on-failure (go-on-brief) false)                ; what a failed setup command does
(outcome setup-brief (ran-not-to-repeat) false)         ; the briefing after setup commands all succeeded
(outcome node-warning (warned) false)                   ; the warning for setup commands that call Node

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
