; The upstream-proxy's model (SPEC-33): one run of the sandbox with the upstream-proxy plugin's routes,
; whichever driver started it, and one request on one of its routes, as clauses "condition over situation
; variables → outcome values". FORMAL_MODEL.md says how it is read.
;
; A situation is one route of the run's configuration (its credential, `containers`, `allowMethods` and
; `allowPaths`, `auth.header`, `auth.accessBoundary`), what the run finds at its start (whether the
; configuration is valid, the authentication file and the entry the route names, whether a GCP token can
; be minted, whether another run already has the proxy running), whether another run still uses the proxy
; as this one ends, and, where the run went on, one request on that route (its method and path against
; the lists, a dot segment, its body's size, whether the credential can be read then, the upstream's
; answer). "Stop with an error message" is a stop: the run's container does not start.

(sections
  "REQUIREMENTS.md: Plugins › upstream-proxy"
  "SECURITY.md: Plugins › upstream-proxy")

; --- the situation ---------------------------------------------------------------------------------------

(declare-const has-routes Bool)   ; the run's configuration gives the plugin a `routes` that is not empty
(declare-const grants Bool)       ; the plugin's settings hold `grants` (UPX-32)
(declare-const routes-bad Bool)   ; one of UPX-31's faults: not a list, a bad name, containers, upstream, port, an empty list
(declare-const auth-extra Bool)   ; a route's `auth` holds a key other than credential, header, accessBoundary (SEC-38)

; The authentication the route's `auth.credential` names: none named, an entry of one of the three types
; a route takes, no entry of that name, an entry of another type.
(declare-datatype Cred ((c-none) (c-api-key) (c-oauth2) (c-gcp) (c-missing) (c-other)))
(declare-const cred Cred)
(declare-const fields-ok Bool)    ; the entry holds every field its type requires
(declare-const file-ok Bool)      ; the authentication file is there and gives its group and others no permission
(declare-const mint-ok Bool)      ; a gcp-service-account's token can be minted (login, grant, access boundary)
(declare-const cred-file Bool)    ; a gcp-service-account entry's credentialFile is in place
(declare-const header-set Bool)   ; the route sets `auth.header`
(declare-const boundary Bool)     ; the route sets `auth.accessBoundary`

(declare-datatype Side ((s-sandbox) (s-siblings) (s-both)))   ; `containers`, both where it is not set
(declare-const side Side)

(declare-const running Bool)      ; a run with the same routes, repository and authentication file has the proxy running
(declare-const others-at-end Bool) ; as this run ends, another run still shares the proxy

; One request on the route, where the run went on.
(declare-const request Bool)
(declare-const methods-set Bool)  ; the route sets `allowMethods`
(declare-const paths-set Bool)    ; the route sets `allowPaths`
(declare-const method-listed Bool) ; the request's method is one of `allowMethods`
(declare-const path-listed Bool)  ; its path lies under a prefix of `allowPaths` (UPX-18)
(declare-const dot Bool)          ; its path has a `.` or `..` segment (UPX-19)
(declare-const big Bool)          ; its body is larger than `maxBodyBytes`
(declare-const cut Bool)          ; its body ends before its Content-Length, or its chunked body is framed wrong or ends early
(declare-const cred-fails Bool)   ; the credential cannot be read, or its token obtained, for this request
(declare-const unreachable Bool)  ; the upstream cannot be reached, or sends nothing within the time-out
(declare-const redirect Bool)     ; the upstream answers with a 3xx
(declare-const env-proxy Bool)    ; the proxy's environment names a proxy (HTTP(S)_PROXY) for the upstream, NO_PROXY not naming it

(define-fun named () Bool (not (= cred c-none)))
(define-fun cred-bad () Bool
  (and named (or (= cred c-missing) (= cred c-other) (not fields-ok) (not file-ok))))
(define-fun gcp () Bool (= cred c-gcp))
; Where the run stops at its start: UPX-31, UPX-32, SEC-38, UPX-08, UPX-23.
(define-fun stops () Bool
  (or grants routes-bad auth-extra cred-bad (and gcp (not mint-ok))))
(define-fun runs () Bool has-routes)
(define-fun up () Bool (and runs (not stops)))   ; the run went on: its container starts with the route

(assert (=> (not (= cred c-gcp)) (and mint-ok (not cred-file) (not boundary))))  ; only a GCP entry is minted
(assert (=> (not named) (and fields-ok (not cred-fails))))
; A running proxy was started for the same routes, so they were valid then (UPX-31, SEC-38 are of the routes).
(assert (=> running (and (not routes-bad) (not auth-extra))))
(assert (=> request up))
(assert (=> (not methods-set) (not method-listed)))
(assert (=> (not paths-set) (not path-listed)))
(assert (=> unreachable (not redirect)))

(define-fun lists () Bool (or methods-set paths-set))
(define-fun permitted () Bool
  (and (not dot) (or (not methods-set) method-listed) (or (not paths-set) path-listed)))
; A request the proxy relays: permitted, within its size, its body whole, its credential at hand
; (UPX-16, UPX-33, UPX-40, UPX-34).
(define-fun relayed () Bool (and request permitted (not big) (not cut) (not cred-fails)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome plugin (runs idle) true)                      ; the sandbox runs the plugin
(outcome startup (stops) false)                        ; the run stops with an error message at its start
(outcome proxy (started shared none) up)               ; what this run does about the host proxy
(outcome at-end (stops-proxy keeps-proxy) up)          ; what becomes of the proxy as this run ends
(outcome proxy-env (starters) false)                   ; whose environment the proxy's upstreams take
(outcome sandbox-route (yes no) up)                    ; the sandbox gets the route's socket and variables
(outcome siblings-route (yes no) up)                   ; the siblings get them
(outcome separation (per-side) false)                  ; each side its own socket directory and variables
(outcome sockets (read-only) false)                    ; how the sockets are mounted
(outcome container-env (expanded) false)               ; containerEnv's values, ${VAR}s expanded
(outcome credential-env (placeholder) false)           ; credentialEnv's values
(outcome container-credential (placeholder-only) false) ; what of a credential the container's SDK holds
(outcome credential-kept (host-proxy) false)           ; where the credential and its tokens are kept
(outcome credential-read (every-request) false)        ; when the proxy reads the credential
(outcome mint-with (credential-file adc) (and up gcp)) ; what a GCP token is minted with
(outcome downscoped (yes) false)                       ; a GCP token exchanged through its access boundary
(outcome allowlist (passes refuses) request)           ; the route's method and path rules on the request
(outcome answer (upstreams r400 r403 r413 r502) request)    ; what the client gets: the upstream's answer, or the proxy's
(outcome sent (key-in-header key-bearer token-bearer nothing) relayed) ; the credential the upstream gets
(outcome own-auth (dropped) false)                     ; the request's own Authorization, api-key, x-api-key, Host
(outcome host (upstream) false)                        ; where the request and credential go
(outcome follows (no) false)                           ; whether the proxy follows a 3xx
(outcome body (whole) false)                           ; what of the request's body the upstream gets
(outcome via (host-proxy) false)                       ; what the relayed request goes through

; --- REQUIREMENTS.md: Plugins › upstream-proxy -----------------------------------------------------------

(clause UPX-01@c03e807804ea has-routes (plugin runs))
(clause UPX-02@37743a75e8c6 (not has-routes) (plugin idle) (proxy none))
(clause UPX-32@299663d17bfa (and runs grants) (startup stops) (proxy none))
(clause UPX-31@d09fbef13c66 (and runs routes-bad) (startup stops))
(clause UPX-03@498ce0d63c52 up (sockets read-only))
(clause UPX-04@f369d6225995 (and relayed (= cred c-api-key) header-set) (sent key-in-header))
(clause UPX-04@f369d6225995 (and relayed (= cred c-api-key) (not header-set)) (sent key-bearer))
(clause UPX-37@6d2cd0b14b51 (and relayed (= cred c-oauth2)) (sent token-bearer))
(clause UPX-05@d5ac7d4e6558 up (container-env expanded))
(clause UPX-06@1de75fec4e6e up (credential-env placeholder))
(clause UPX-08@31efadcbf2aa (and runs cred-bad) (startup stops))
(clause UPX-09@eac9d65315a6 (and relayed (not named)) (sent nothing))
(clause UPX-36@8ff981820380 relayed (own-auth dropped))
(clause UPX-10@c334c48a6403 (and up (not (= side s-siblings))) (sandbox-route yes))
(clause UPX-10@c334c48a6403 (and up (= side s-siblings)) (sandbox-route no))
(clause UPX-10@c334c48a6403 (and up (not (= side s-sandbox))) (siblings-route yes))
(clause UPX-10@c334c48a6403 (and up (= side s-sandbox)) (siblings-route no))
(clause UPX-11@f685e43eaddb up (separation per-side))
(not-modelled UPX-12@f5fd436ae57c "how the user is to treat the sides' separation, a guidance: no outcome of a run")
(clause UPX-13@1e225a1ddaf5 (and up gcp cred-file) (mint-with credential-file))
(clause UPX-13@1e225a1ddaf5 (and up gcp (not cred-file)) (mint-with adc))
(clause UPX-13@1e225a1ddaf5 (and relayed gcp) (sent token-bearer))
(not-modelled UPX-14@27d6b866d269 "a precondition in Google Cloud's IAM, not the sandbox's behaviour; a missing grant is UPX-23's stop")
(clause UPX-15@3801fdabe983 (and up gcp boundary) (downscoped yes))
(clause UPX-23@f52c35537ec2 (and runs gcp (not mint-ok)) (startup stops))
(clause UPX-16@ee405656763b (and request lists permitted) (allowlist passes))
(clause UPX-16@ee405656763b (and request lists (not permitted)) (allowlist refuses) (answer r403))
(clause UPX-17@41291bbf347b (and request (not lists) (not dot)) (allowlist passes))
(not-modelled UPX-18@d2f823da8bb7 "what UPX-16's 'lies under a prefix' means: the situation's path-listed")
(clause UPX-19@3a25109e2460 (and request dot) (allowlist refuses) (answer r403))
(clause UPX-33@30b8eb4b577e (and request permitted big) (answer r413))
(clause UPX-39@9aaa88619bae relayed (body whole))
(clause UPX-40@35891e6161b0 (and request permitted (not big) cut) (answer r400))
(clause UPX-34@0e82fadc0b67 (and request permitted (not big) (not cut) cred-fails) (answer r502))
(clause UPX-35@b460c03e0306 (and relayed unreachable) (answer r502))
(clause UPX-20@890df13fcb26 relayed (host upstream))
(clause UPX-38@2641989f706f (and relayed (not unreachable)) (answer upstreams))
(clause UPX-21@608ca1d5c30c (and relayed redirect) (follows no))
(clause UPX-41@404b9854a034 (and relayed env-proxy) (via host-proxy))
(clause UPX-24@5a32cdac32ed (and up (not running)) (proxy started))
(clause UPX-24@5a32cdac32ed (and up running) (proxy shared))
(clause UPX-24@5a32cdac32ed (and up (not others-at-end)) (at-end stops-proxy))
(clause UPX-24@5a32cdac32ed (and up others-at-end) (at-end keeps-proxy))
(clause UPX-25@8710ee6a3f0c up (proxy-env starters))
(clause UPX-29@28e3bae4a065 (and up named) (credential-read every-request))

; --- SECURITY.md: Plugins › upstream-proxy ---------------------------------------------------------------

(clause UPX-07@467a7fb5a68e (and up named) (credential-kept host-proxy))
(clause UPX-30@2a751c23cec8 up (container-credential placeholder-only))
(clause SEC-38@18da1c48bf80 (and runs auth-extra) (startup stops) (proxy none))
