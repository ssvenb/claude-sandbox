; The authentications' model (SPEC-30): the authentication file, the authentication types and the
; authentication settings, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one of four places the authentication file is read from: the sandbox's run, whichever
; driver started it; the web UI's settings form; the web UI's menu General; a plugin's `suggest`
; program, which is handed a directory made for it, where a host stage is handed its run's plan's (AUTH-24). For a run: whether there is
; an authentication file, the types the plugins and agents declare (malformed, declared differently, the setting's type
; declared by none), the one authentication setting of the run that names an entry (none, one taking
; one type that the sandbox checks, or one its owner reads itself), the entry it names and one field of
; its `fills`, how the run got the name (`--set`, a list of `{kind, auth}` entries) and whether `--set`
; names a variable an entry fills. For the page: a secret field set, an upload, a save, whether what it saves is well formed and whether it
; sends a masked secret back. "Stop with an error message" is a stop: the run's host stages and its
; container do not start.

(sections
  "src/interfaces/driver/spec/REQUIREMENTS.md: Authentications › The authentication file"
  "src/services/credentials/spec/REQUIREMENTS.md: Authentications › The authentication file"
  "web/spec/REQUIREMENTS.md: Authentications › The authentication file"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Authentications › Authentication types"
  "src/interfaces/driver/spec/REQUIREMENTS.md: Authentications › Authentication settings"
  "SECURITY.md: Authentications › The authentication file"
  "src/services/credentials/spec/SECURITY.md: Authentications › The authentication file"
  "src/services/credentials/spec/SECURITY.md: Authentications › Authentication types"
  "web/spec/SECURITY.md: Authentications › Authentication types")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Ctx ((c-run) (c-form) (c-general) (c-suggest)))   ; a run; the settings form; menu General; a plugin's suggest program run
(declare-const ctx Ctx)

(declare-const file-there Bool)   ; there is an authentication file (somebody saved one)
(declare-const file-bad Bool)     ; what is saved as it is not a JSON object of entries keyed by name, each an object

(declare-const decl-bad Bool)     ; a plugin's or agent's `authTypes` is malformed (AUTH-29)
(declare-const conflict Bool)     ; two plugins or agents declare one type differently
(declare-const undeclared Bool)   ; no plugin or agent declares the setting's type

; The run's authentication setting that names an entry (its variable set): none; one with an `env` of its
; own taking one type, which the sandbox checks; one taking several types or a route's credential, which
; its owner reads itself.
(declare-datatype Setting ((st-none) (st-one) (st-multi)))
(declare-const setting Setting)
(declare-const has-fills Bool)    ; the setting (or its kind) has `fills`

(declare-datatype Entry ((e-ok) (e-missing) (e-other) (e-lacks)))
(declare-const entry Entry)       ; the entry named: complete, not in the file, of another type, lacking a required non-File field

; One field of the setting's `fills`: none considered, a field other than a File field, a required File
; field, an optional File field.
(declare-datatype Field ((f-none) (f-value) (f-req-file) (f-opt-file)))
(declare-const field Field)
(declare-const field-has Bool)    ; the entry has a value for that (non-File) field
(declare-const file-in Bool)      ; that File field's file is in place

(declare-const cli Bool)          ; the CLI driver (run.sh) started the run
(declare-const set-var Bool)      ; `--set` gave the setting's variable
(declare-const set-fills Bool)    ; `--set` names a variable an authentication setting fills
(declare-const list-set Bool)     ; the configuration's list of {kind, auth} entries names an entry
(declare-const kind-wo Bool)      ; that list is marked `withoutRole` (for a configuration without a role)

(declare-const secret-set Bool)   ; an entry's secret field holds a value
(declare-const own-id Bool)       ; the entry is on the sandbox's own identity, and the setting mints with it (AUTH-38, USR-12)
(declare-const upload-host Bool)  ; the uploaded file is a Google credential that rests on the host, or none at all (AUTH-43)
(declare-const upload-name Bool)  ; the entry that a file is uploaded for, or that is saved with a type that requires one, has a name that no file can be kept under (AUTH-47)
(declare-const file-type Bool)    ; an entry that is saved is of a type that requires a File field
(declare-const upload-given Bool) ; a File field's file is uploaded
(declare-const saving Bool)       ; the menu General saves the authentications
(declare-const save-back Bool)    ; that save sends a secret back as `(saved, not shown)`
(declare-const saved-there Bool)  ; a value is saved for that secret under that entry's name

(define-fun run () Bool (= ctx c-run))
(define-fun form () Bool (= ctx c-form))
(define-fun general () Bool (= ctx c-general))
(define-fun named () Bool (and run (not (= setting st-none))))
(define-fun named1 () Bool (and run (= setting st-one)))

(assert (=> (not file-there) (= entry e-missing)))
(assert (=> file-bad saving))
(assert (=> (not run) (and (= setting st-none) (not cli) (not list-set))))
(assert (=> (or set-var set-fills) cli))
(assert (=> cli run))
(assert (=> set-var (not (= setting st-none))))
(assert (=> (not (= setting st-one)) (and (not has-fills) (not undeclared))))
(assert (=> (not has-fills) (= field f-none)))
(assert (=> (not (= field f-value)) (not field-has)))
(assert (=> (not (or (= field f-req-file) (= field f-opt-file))) (not file-in)))
(assert (=> (and list-set (not kind-wo)) (and (= setting st-one) has-fills)))
(assert (=> (not general) (and (not secret-set) (not upload-given) (not saving))))
(assert (=> upload-host upload-given))
(assert (=> file-type saving))
(assert (=> upload-name (or upload-given file-type)))
(assert (=> own-id (and (= field f-opt-file) (not file-in))))   ; the file that is in place comes first (AUTH-38)
(assert (=> save-back saving))
(assert (=> (not save-back) (not saved-there)))

; Where the run stops before its host stages: AUTH-26, AUTH-27, AUTH-29, AUTH-15.
(define-fun stops () Bool
  (and run (or set-fills
               (and named1 (or conflict decl-bad undeclared (not (= entry e-ok)))))))
(define-fun fills-one () Bool (and named1 (not stops)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome file-at (auth-json) false)                  ; the authentication file: auth.json, which the credentials service keeps
(outcome startup (stops) false)                      ; the run stops with an error message before its host stages
(outcome types-from (all-manifests) false)           ; where the types come from: every plugin's and agent's manifest
(outcome types (one) false)                          ; identical declarations taken as one type
(outcome entry-from (set) false)                     ; the setting's entry taken from --set, for that run alone
(outcome kind-var (entry-name unset) (and run list-set))  ; a kind's variable
(outcome fill (value unset path) (and fills-one (not (= field f-none))))  ; the fills variable of the field
(outcome file-from (own-file) false)                 ; a File field's place: a file of its own for the entry and the field
(outcome owner-reads (itself) false)                 ; the setting's owner reads the entry from the file itself
(outcome stage-env (plan-dir own-dir) false)         ; which directory every host stage (the plan's) and suggest program (one made for it) is handed
(outcome container (plugin-handed) false)            ; what of the file reaches the container
(outcome form-offers (names) form)              ; the settings form's choice for an authentication setting
(outcome page-contents (none) false)                 ; entries' contents sent to the page outside menu General
(outcome secret (placeholder) false)                 ; how a set secret reaches the page
(outcome save-back-result (kept refused) (and general save-back))
(outcome upload (kept refused) (and general upload-given))   ; an uploaded File field's file
(outcome save-result (refused) false)                ; a save of the authentication file
(outcome file-state (shown) false)                   ; whether a File field's file is in place, its kind, size, time

; --- REQUIREMENTS.md: Authentications › The authentication file ------------------------------------------

(clause AUTH-01@5fd921da0a70 true (file-at auth-json))
(clause AUTH-03@d7e7fa896deb (and fills-one (or (= field f-req-file) (= field f-opt-file))) (file-from own-file))
(clause AUTH-20@063b3de2487b (and general upload-given (not upload-host) (not upload-name)) (upload kept))
(clause AUTH-21@da09b281276d general (file-state shown))
(clause AUTH-04@cda85b1721c8 (and fills-one (= field f-opt-file) (or file-in own-id)) (fill path))
(clause AUTH-04@cda85b1721c8 (and fills-one (= field f-opt-file) (not file-in) (not own-id)) (fill unset))
(clause AUTH-25@f3e6b6b046c5 (and fills-one (= field f-req-file)) (fill path))
(not-modelled AUTH-06@3f0151525a8d "what the manifests and projects may hold: a standalone fact of the declarations, no outcome of a run")
(clause AUTH-07@845d656a3829 form (form-offers names))
(clause AUTH-22@caaf2811490b form (page-contents none))
(clause AUTH-08@e2cd933d22e9 (and run set-var) (entry-from set))
(clause AUTH-26@2a5864e203c6 (and run set-fills) (startup stops))
(clause AUTH-27@4444d2ec4553 (and named1 (or undeclared (not (= entry e-ok)))) (startup stops))
(clause AUTH-28@6be05a359c8b (and general file-bad) (save-result refused))
(clause AUTH-09@31cfe0eafbfa run (container plugin-handed))
(not-modelled AUTH-37@9cca688b20e5 "the signing key and the issuer: a standalone fact of the credentials service")
(not-modelled AUTH-38@13432881a6db "which entry is on the sandbox's own identity is the situation's own-id; what a provider's name looks like is a standalone fact")
(not-modelled AUTH-39@65873fda81cc "what a signed token holds and when another is signed: no outcome of a run's start, the settings form or a save")
(not-modelled AUTH-40@6b0fc1840767 "an entry's subject: a standalone fact; a run that names an entry without one is USR-14's stop")
(not-modelled AUTH-41@ef8844e76bff "what menu General shows to register with Google: a standalone fact")
(not-modelled AUTH-42@d5f67fa52036 "what menu General shows of an entry's subject: a standalone fact")
(clause AUTH-47@004ffc11000b (and general upload-given upload-name) (upload refused))
(clause AUTH-47@004ffc11000b (and general file-type upload-name) (save-result refused))
(clause AUTH-43@22e12d9734f6 (and general upload-host) (upload refused))
(not-modelled AUTH-44@1c29ffc7be3b "the check that the user starts: it changes nothing, no outcome of a run, the settings form or a save")
(not-modelled AUTH-45@144445e38e13 "the second signing key and the key sets shown with it: no outcome of a run, the settings form or a save")
(not-modelled AUTH-46@b9baa8b8466d "the change of the signing key, its two ends in one sentence: no outcome of a run, the settings form or a save")
(not-modelled AUTH-10@841b5374afc6 "where tokens are minted: a standalone fact (SEC-09), the token providers' models' outcome")

; --- REQUIREMENTS.md: Authentications › Authentication types ---------------------------------------------

(clause AUTH-12@3b4e04e2e9ad named1 (types-from all-manifests))
(clause AUTH-29@e2702d950a4a (and named1 decl-bad) (startup stops))
(clause AUTH-14@b800904f7b2e (and named1 (not conflict)) (types one))
(clause AUTH-15@7b104dfa4dd1 (and named1 conflict) (startup stops))
(not-modelled AUTH-16@6e35aed3bd87 "the types the plugins and agents declare, a table of facts: the model's situation is an entry's completeness")

; --- REQUIREMENTS.md: Authentications › Authentication settings ------------------------------------------

(not-modelled AUTH-17@aaea533cfe04 "what a setting may declare: a standalone fact of the manifests, no outcome of a run")
(clause AUTH-23@e13aa91d6f95 (and fills-one (= field f-value) field-has) (fill value))
(clause AUTH-23@e13aa91d6f95 (and fills-one (= field f-value) (not field-has)) (fill unset))
(clause AUTH-18@17e892287639 (and run list-set (not kind-wo)) (kind-var entry-name))
(clause AUTH-18@17e892287639 (and run list-set kind-wo) (kind-var unset))
(clause AUTH-19@b95f661d680c (and named (not stops) (not has-fills)) (owner-reads itself))
(clause AUTH-24@19375be8333a (and run (not stops)) (stage-env plan-dir))
(clause AUTH-24@19375be8333a (= ctx c-suggest) (stage-env own-dir))

; --- SECURITY.md: Authentications › The authentication file ----------------------------------------------

(not-modelled SEC-136@7f350d93da10 "who can call an export: a standalone fact, no outcome of a run, the settings form or a save")
(not-modelled SEC-137@a8fde4ce94e4 "where an export's file may lie: no outcome of a run, the settings form or a save")
(not-modelled SEC-138@98265dd83098 "what an export says: a standalone fact")
(not-modelled SEC-140@cf0b16a7b5fb "that the signing key stays in its service, and what it signs: a standalone fact, no outcome of a run, the settings form or a save")
(not-modelled SEC-141@33a3867e3182 "who is given a signed token: a standalone fact of the services' callers; what of the file reaches the container is AUTH-09's")
(not-modelled SEC-142@f4b9e40c265c "what is documented: a standalone fact")

; --- SECURITY.md: Authentications › Authentication types -------------------------------------------------

(clause AUTH-13@4e64d1ea5211 (and general secret-set) (secret placeholder))
(clause SEC-48@49e3fa67f44e (and general save-back saved-there) (save-back-result kept))
(clause SEC-48@49e3fa67f44e (and general save-back (not saved-there)) (save-back-result refused))
