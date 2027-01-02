; Who may reach what: one connection that somebody tries to open, as it meets the gateway. FORMAL_MODEL.md says how this is read.
; A situation is one caller, one target, and what the policy, the route and the target's sidecar are like then.

(sections
  "SECURITY.md: Who may reach what"
  "src/services/gateway/spec/REQUIREMENTS.md: Targets"
  "src/services/gateway/spec/REQUIREMENTS.md: Secret routes"
  "src/services/gateway/spec/REQUIREMENTS.md: Program routes")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Caller ((driver) (run-container) (outsider)))   ; outsider: a process of the host, or a container that is on no cable
(declare-datatype Target ((service) (sidecar) (secret-route) (program-route)))
(declare-const caller Caller)
(declare-const target Target)
(declare-const claims-other Bool)  ; the caller says that it is another one
(declare-const named Bool)         ; the policy names this caller, this target and, for a service, this operation together
(declare-const method-ok Bool)     ; the request's method is one of the route's, or the route names none
(declare-const path-ok Bool)       ; the same of its path
(declare-const escaped Bool)       ; the path has an escaped slash
(declare-const secret-valid Bool)  ; the route has a secret that is valid
(declare-const ready Bool)         ; the target's sidecar is ready

(assert (=> (= caller outsider) (not named)))
(define-fun http () Bool (or (= target service) (= target secret-route)))
(define-fun behind-sidecar () Bool (or (= target sidecar) (= target program-route)))
(define-fun request () Bool (and named (= target secret-route)))
(define-fun allowed () Bool (and method-ok path-ok))

; --- outcomes --------------------------------------------------------------------------------------------

(outcome opened (yes no) false)                          ; the connection to a cable, as such
(outcome taken-for (its-cable its-claim) (not (= caller outsider)))
(outcome reached (yes no) (not (and named (= target sidecar) (not ready))))  ; a sidecar that is not ready: SBX-84's
(outcome status (s400 s403 s503) (and http (not (= caller outsider)) (or (not named) (and (= target secret-route) (or escaped (not allowed) (not secret-valid))))))
(outcome service-told (by-gateway by-caller) (and named (= target service)))
(outcome found-by (name address) named)
(outcome logged (yes no) false)

; --- clauses ---------------------------------------------------------------------------------------------

(clause SEC-162@5a730b97e96f (not (= caller outsider)) (taken-for its-cable))
(clause SEC-163@63298b0a55d9 (not named) (reached no))
(clause SEC-164@eb0dd58f4d8f (and named (= target service)) (service-told by-gateway))
(clause SEC-165@7dd2e4dab0e8 (= caller outsider) (opened no))
(not-modelled SEC-103@d3db8d8d6674 "what a service makes of the name it is told; SEC-164 says who tells it")
(not-modelled SEC-113@ab6dd3560162 "what the README says")

(clause GATE-06@32d155f7438e named (found-by name))
(clause GATE-07@9f21e7c08387 (and named (= target service)) (reached yes))
(clause GATE-07@9f21e7c08387 (and (not named) http (not (= caller outsider))) (status s403))
(clause GATE-08@0568892bab8f (and (= caller run-container) (not named)) (logged yes))
(clause GATE-13@1db5854f4439 (and named (= target sidecar) ready) (reached yes))

(clause UPX-19@3d9ecf10d33d (and request escaped) (reached no) (status s400))
(clause UPX-16@b53c6f7471a5 (and request (not escaped) (not allowed)) (reached no) (status s403))
(clause UPX-34@4759ae829c29 (and request (not escaped) allowed (not secret-valid)) (reached no) (status s503))
(clause GATE-09@0b6317df76d8 (and request (not escaped) allowed secret-valid) (reached yes))
(not-modelled UPX-21@574d8f80b81e "what is done with an answer, not who reaches what")
(not-modelled CPX-11@37bc93659240 "how long an answer may take")

(clause GATE-10@b6e00d52f9a7 (and named (= target program-route) ready) (reached yes))
(clause GATE-12@b91bb1d04e72 (and named (= target program-route) (not ready)) (reached no))
(not-modelled GATE-11@0b94d569ff22 "a refusal as the run starts, before there is a connection")
