; The part of the model `agents` of before step 6.1 that is `src/interfaces/agent`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Agents"
  "REQUIREMENTS.md: Agents › The agent interface")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((ev-start) (ev-sign-in) (ev-forget)))   ; a run's start, or a hook outside a run
(declare-const event Event)

; The agent interface.
(declare-const reg-bad Bool)      ; agent.py has no register(api), or it or a home or host hook raises or dies
(declare-const has-bash Bool)     ; the agent has a home.sh, host.sh, after-sign-in.sh or forget-run.sh
(declare-const registered Bool)   ; outside a run: the agent registered hooks of the event's kind
(declare-const hook-fails Bool)   ; outside a run: one of those hooks raises
(declare-const signed-in Bool)   ; the agent service keeps a login of the agent, from a sign-in on the dashboard (with a sign-in alone)
(declare-const other-stop Bool)   ; a stop of another model's (the agent settings', a plugin's)
(define-fun start () Bool (= event ev-start))
(define-fun outside () Bool (not start))
(define-fun loaded () Bool (and start (not reg-bad) (not has-bash)))   ; the agent's hooks run
(declare-const own-stops Bool)   ; a stop for a reason of the agent's own
(define-fun stops () Bool (or reg-bad has-bash own-stops other-stop))
(assert (=> start (and (not registered) (not hook-fails))))
(assert (=> (not registered) (not hook-fails)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome startup (stops) false)                          ; the start stops with an error message
(outcome hooks-from (register) false)                    ; where the agent's host hooks come from
(outcome home-hooks (before-plugins) false)              ; when on_home hooks run
(outcome host-hooks (after-plugins) false)               ; when on_start hooks run
(outcome event-hooks (run) (and outside registered))     ; the agent's after-sign-in or forget-run hooks
(outcome hook-report (failed) false)                     ; what the sandbox says of a failed one
(outcome event-result (signed-in run-deleted) false)     ; the sign-in, the run's deletion, either way

; --- REQUIREMENTS.md: Agents -----------------------------------------------------------------------------

(not-modelled AGT-01@008ce5d9a042 "one agent per container, the run's agent: SET-48 and SET-54's choice, in the agent settings' model; no outcome here")
(not-modelled AGT-03@1775dd99f63b "the agents shipped, a standalone fact, cannot conflict")
(not-modelled AGT-04@a5b6485d70e9 "what the image holds, the image build's (SPEC-27): no outcome of a run's start")
(not-modelled AGT-05@9c737c03f577 "a consequence of INST-33's tags, in the image build's model")
(not-modelled AGT-89@8405b74d1e6c "how the run's container is started (an init process as its PID 1): a standalone fact, no outcome of a run's start")

; --- REQUIREMENTS.md: Agents › The agent interface -------------------------------------------------------

(clause AGT-74@73762af002e3 loaded (hooks-from register))
(clause AGT-75@e72d87f18e89 loaded (home-hooks before-plugins))
(clause AGT-76@1b20b1e2b23c loaded (host-hooks after-plugins))
(not-modelled AGT-77@d9583e024e9c "the helpers the hooks are handed, PLG-21's: a standalone fact, cannot conflict")
(clause AGT-78@119daf366c28 (and (= event ev-sign-in) registered) (event-hooks run))
(clause AGT-79@d7855819d575 (and (= event ev-forget) registered) (event-hooks run))
(clause AGT-80@de621560d9ae (and start reg-bad) (startup stops))
(clause AGT-81@69950881aa33 (and outside hook-fails) (hook-report failed))
(clause AGT-81@69950881aa33 (and (= event ev-sign-in) hook-fails) (event-result signed-in))
(clause AGT-81@69950881aa33 (and (= event ev-forget) hook-fails) (event-result run-deleted))
(not-modelled AGT-82@c20190fe1ea2 "what the checkout's agents hold, a standalone fact; AGT-83 is what the sandbox does where one has more")
(clause AGT-83@5416654475d5 (and start has-bash) (startup stops))
(not-modelled AGT-92@afe568d908ab "what a manifest may declare of a sign-in: a standalone fact of the manifests, checked by their test")
