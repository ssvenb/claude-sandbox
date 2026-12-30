; The sessions' model (SPEC-26): run.sh and the sessions of the session daemon it starts, attaches to,
; stops and lists, one call of run.sh, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one call: what run.sh is asked (its mode), whether it is in a terminal, which sessions
; the session daemon holds, and, where run.sh attaches its terminal to a session, what ends that.
; A run's arguments are taken as valid: their own refusals (a usage error, CFG-20, VIRT-03, …) belong to
; other sections, and happen in the run, so in its session; such a run ends (end = run-ends).
; "Stop with an error message" is a stop: run.sh starts no session and attaches to none after it.

(sections
  "drivers/cli/spec/REQUIREMENTS.md: Installation and running › Sessions"
  "src/services/sandbox/spec/REQUIREMENTS.md: Installation and running › Sessions"
  "web/spec/REQUIREMENTS.md: Installation and running › Sessions"
  "REQUIREMENTS.md: Installation and running › Host prerequisites")

; --- the situation ---------------------------------------------------------------------------------------

; What run.sh is given: a run's arguments without --chat, with --chat, --attach <id>, --stop <id>, --list.
(declare-datatype Mode ((m-run) (m-chat) (m-attach) (m-stop) (m-list)))
(declare-const mode Mode)
(define-fun runs-a-run () Bool (= mode m-run))
(define-fun attach () Bool (= mode m-attach))
(define-fun stop () Bool (= mode m-stop))

(declare-const tty Bool)        ; standard input and standard output are both a terminal
(declare-const known Bool)      ; --attach/--stop: <id> is a session the daemon holds, or its run's id
(declare-const live Bool)       ; a run's arguments: a session of that run is running
(declare-const web-session Bool) ; that session (the live one, or the one <id> names) was started from the web UI
(declare-const taken Bool)      ; a run's arguments: another run with the same run id is open on the sandbox service, or its container runs and it is not known to be ending
(declare-const ending Bool)     ; a run's arguments: another run with the same run id has closed and still ends
(declare-const ended Bool)      ; --attach: the session <id> names has ended already

; What ends the attachment of run.sh's terminal to a session: the session's run ends (its agent ended, or
; the run stopped before its agent started), the terminal is closed, the user detaches (Ctrl-P Ctrl-Q);
; none where run.sh attaches to no session.
(declare-datatype End ((run-ends) (closes) (detaches) (none)))
(declare-const end End)

(assert (=> (not (or attach stop)) (not known)))
(assert (=> (not runs-a-run) (not live)))
(assert (=> (not (or known live)) (not web-session)))
(assert (=> (not (and attach known)) (not ended)))
; Another run has the run id, open or ending (one or the other), so no session of this run is live.
(assert (=> (or taken ending) (and (or runs-a-run (= mode m-chat)) (not live))))
(assert (not (and taken ending)))

; Where run.sh attaches its terminal to a session: INST-01, INST-116 and INST-03's conditions, past the
; refusals of INST-07, INST-112 and INST-113.
(define-fun attached () Bool
  (and tty (not web-session) (or runs-a-run (and attach known))))
(assert (= attached (not (= end none))))
; A session that has ended already ends the attachment at once (INST-44's "has ended already").
(assert (=> ended (= end run-ends)))
; A run that is refused for the run id ends in its session, as any refusal of the run's own does.
(assert (=> (and taken attached) (= end run-ends)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome starts (yes no) runs-a-run)                       ; run.sh starts a new session
(outcome attaches (yes no) (or runs-a-run attach))         ; run.sh attaches its terminal to a session
(outcome session (runs ends) (or attached (and stop known))) ; what becomes of that session
(outcome removed (yes) false)                              ; run.sh removes the session from those the daemon holds
(outcome lists (yes) false)                                ; run.sh prints the sessions the daemon holds
(outcome first-hook (after-other) false)                   ; when the run's job, and so its first hook, starts
(outcome said (attach-again opens-in-web runs-already) false) ; what run.sh says as it ends
(outcome error (yes) false)                                ; run.sh stops with an error message
; run.sh's exit status: 0, 1, the session's, the run's. A closed terminal may take run.sh with it (a
; SIGHUP), and the requirements say nothing of its exit status there.
(outcome status (zero one of-session of-run) (not (= end closes)))

; --- Sessions --------------------------------------------------------------------------------------------

(clause INST-01@030a75098cb6 (and runs-a-run tty (not live)) (starts yes) (attaches yes))
(clause INST-147@533770f4b413 (and taken (or tty (= mode m-chat))) (session ends) (said runs-already))
(clause INST-148@76459eff98b7 (and ending (or tty (= mode m-chat))) (first-hook after-other))
(clause INST-116@7cbf9815acc7 (and runs-a-run tty live (not web-session)) (starts no) (attaches yes))
(clause INST-02@b92355a70e3b (and attached (or (= end closes) (= end detaches))) (session runs))
(clause INST-115@a8dc326745ad (and attached (= end detaches)) (said attach-again) (status zero))
(clause INST-03@f2e1019a3134 (and attach tty known (not web-session)) (attaches yes))
(not-modelled INST-04@b163642ab93f "what the web UI lists, not what run.sh or the session daemon does: no other requirement here speaks of it")
(clause INST-05@6708ece246ac (= end run-ends) (session ends))
(clause INST-44@6d309998efe9 (and attached (= end run-ends)) (status of-session))
(clause INST-114@7bf53520d3e5 (and attached (= end run-ends)) (removed yes))
(clause INST-06@e29328ba8f25 (and stop known) (session ends) (removed yes) (status zero))
(clause INST-110@1a7d8dcc2c42 (= mode m-list) (lists yes) (status zero))
(not-modelled INST-143@05a4f01ac5e8 "a standalone fact: what one listed line holds for an orchestrator's run on a project; the model's outcome is whether run.sh lists, not what a line says")
(clause INST-111@29c8548adc32 (= mode m-chat) (starts yes) (status of-run))
(clause INST-07@737805307d37 (and (or runs-a-run attach) (not tty))
  (starts no) (attaches no) (error yes) (status one))
(clause INST-112@f18c2ea3b302 (and (or attach stop) (not known)) (attaches no) (error yes) (status one))
(clause INST-113@67e82dd246e3 (and tty web-session (or runs-a-run attach))
  (starts no) (attaches no) (said opens-in-web) (error yes) (status one))

; --- Host prerequisites ----------------------------------------------------------------------------------

(not-modelled INST-141@44c77c17f6b6 "a standalone fact (where the session folders are, fixed under HOME, and at which address the session daemon is reached): no outcome of a run.sh call")
(not-modelled INST-142@24a4872a6afb "which session daemon a call reaches (the sandbox service's container, never one a process starts): the model takes the session daemon as one, no outcome of a run.sh call tells them apart")
(not-modelled INST-08@c14a2e3d8fe4 "a standalone fact (what the host needs): no outcome of a run.sh call")
(not-modelled INST-99@6c7555db37ed "a standalone fact (no bash needed): what the host side is written in, not what a call does")
(not-modelled INST-100@a15b2d7adcdc "a standalone fact (which shell scripts the host side has), not what a call does")
(not-modelled INST-101@b65fa8f4b268 "a standalone fact (what the launchers run under and do), not what a call does")
(not-modelled INST-09@ba733ad07ab7 "a host prerequisite of an option; the refusal without Sysbox is VIRT-03's, outside the modelled sections")
(not-modelled INST-162@17f3f02f6c33 "whom run.sh asks, and that it opens no file: how it does its work, no outcome of a call")
(not-modelled INST-163@c0975b5759bd "what run.sh --log prints: a standalone fact, no outcome of a start, an attachment or a stop")
