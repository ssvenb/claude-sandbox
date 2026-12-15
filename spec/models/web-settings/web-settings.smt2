; The web UI's settings' model (SPEC-42): the project settings form and the settings menu with its General,
; Projects, Agents and Roles sheets, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one action in the settings, with what it finds:
;   - a settings file saved: whether every declared value is of its type, whether a setting of type `role`
;     names a role roles.json does not hold, and whether the form was saved from the form or the JSON view;
;   - a project, a project group or an agent profile deleted: what still uses it;
;   - Update and restart: whether pulling main and install.sh succeed, whether the server runs under
;     systemd and off loopback, and one other unit a driver declares: running or not, and its restart;
;     and whether the program the server's own unit runs is gone after the update;
;   - a role form's section for a project group drawn and saved: whether the group's agent takes a model,
;     whether its models can be listed, how their list answered, and whether the saved model is listed.

(sections
  "REQUIREMENTS.md: Web UI › Project settings form"
  "REQUIREMENTS.md: Web UI › Settings menu"
  "REQUIREMENTS.md: Web UI › Settings menu › General"
  "REQUIREMENTS.md: Web UI › Settings menu › Projects"
  "REQUIREMENTS.md: Web UI › Settings menu › Agents"
  "REQUIREMENTS.md: Web UI › Settings menu › Roles"
  "SECURITY.md: Web UI › Settings menu › Roles")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((e-save) (e-del-project) (e-del-group) (e-del-profile) (e-update) (e-role-form)
                         (e-role-save) (e-list-off)))
(declare-const event Event)

; A settings file saved.
(declare-const typed-ok Bool)        ; every declared value is of its type (WEB-55)
(declare-const role-missing Bool)    ; a setting of type role names a role roles.json does not hold (WEB-185)
(define-fun save () Bool (= event e-save))
(define-fun saved () Bool (and save typed-ok (not role-missing)))

; Deleting.
(declare-const has-sessions Bool)    ; the project has sessions
(declare-const group-used Bool)      ; the group still contains a project or a role
(declare-const profile-named Bool)   ; a group's agentProfile names the profile

; Update and restart.
(declare-const step-fails Bool)      ; pulling main or install.sh fails
(declare-const systemd Bool)         ; the server runs under systemd
(declare-const off-loopback Bool)    ; the server listens off loopback
(declare-const unit-running Bool)    ; another unit a driver declares runs (as a user or a system unit)
(declare-const restart-fails Bool)   ; restarting it is refused or fails
(declare-const program-gone Bool)    ; the program the server's own unit's ExecStart runs no longer exists (WEB-64)
(assert (=> (not systemd) (not program-gone)))   ; no unit of its own without systemd
(assert (=> (not systemd) (not unit-running)))   ; without systemd no unit runs (WEB-237)
(assert (=> (not unit-running) (not restart-fails)))
(assert (=> step-fails (not restart-fails)))     ; no unit is restarted after a failed step
(define-fun update () Bool (= event e-update))
(define-fun goes-on () Bool (and update (not step-fails)))

; A role form's section for a project group.
(declare-const takes-model Bool)     ; the group's agent takes a model (SET-58)
(declare-const takes-effort Bool)    ; the group's agent takes a reasoning effort (SET-57)
(declare-datatype Answer ((a-list) (a-redirect) (a-error)))   ; the model list's answer: the models, a 3xx, no credential, no answer or another error
(declare-const answer Answer)
(declare-const saved-listed Bool)    ; the role's saved model for the group is among those listed
(define-fun form () Bool (or (= event e-role-form) (= event e-role-save)))
(define-fun listed () Bool (and form takes-model (= answer a-list)))
(define-fun unlisted () Bool (and listed (not saved-listed)))
(assert (=> (not (= answer a-list)) saved-listed))   ; nothing listed to miss it from

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

(outcome write (refused) false)                      ; the file saved
(outcome refusal-names (role) false)                 ; what a refusal names
(outcome kept (unknown-keys) false)                  ; what the form has no control for
(outcome next-session (reads-file) false)
(outcome deletes (project-file-only group-and-settings refused) (or (= event e-del-project) (= event e-del-group)))
(outcome profile-deletion (refused) false)
(outcome refusal-lists (groups) false)
(outcome pull-install (run) false)                   ; pulling main and running install.sh
(outcome bind (given) false)                         ; install.sh's --bind
(outcome unit (restarted left) goes-on)              ; the other unit
(outcome self (restarts stays) update)               ; the server itself
(outcome report (not-in-full step-output restart-by-hand) false)
(outcome model-entry (dropdown-of-listed) false)     ; how a model is given in the form
(outcome model-change (none) false)
(outcome reason (said) false)
(outcome selection (none-with-note) false)
(outcome saved-model (removed) false)
(outcome effort-entry (dropdown-five) false)
(outcome list-answer (error) (and form takes-model (= answer a-redirect)))
(outcome location (not-asked) false)
(outcome plugin-fields (faded-no-input) false)

; --- REQUIREMENTS.md: Web UI › Project settings form -------------------------------------------------------

(not-modelled WEB-50@3b964c158346 "which file a project's form edits: a standalone fact, cannot conflict")
(not-modelled WEB-128@93daa683697e "which settings the project's form shows: a standalone fact, cannot conflict")
(not-modelled WEB-51@79a41fc84bf4 "how the form is drawn: a standalone fact, cannot conflict")
(not-modelled WEB-52@ef4232580614 "how a default is shown: a standalone fact, cannot conflict")
(not-modelled WEB-53@0a484afdc5f4 "the filter: a standalone fact, cannot conflict")
(not-modelled WEB-54@43660dcf7ec5 "the JSON view: a standalone fact, cannot conflict")
(clause WEB-55@f858267d9c4b (and save (not typed-ok)) (write refused))
(clause WEB-56@7dc2c4b96921 saved (kept unknown-keys))
(clause WEB-57@882f8edffba1 saved (next-session reads-file))
(not-modelled WEB-146@0ee04c37e78e "how a list of roles is drawn: a standalone fact, cannot conflict")
(not-modelled WEB-184@8d58b6fda964 "how a role setting is drawn: a standalone fact, cannot conflict")
(clause WEB-185@1175e4b0cd75 (and save role-missing) (write refused) (refusal-names role))
(not-modelled WEB-156@1750fc418b05 "how a list defaulting to all is drawn and saved: a standalone fact, cannot conflict")

; --- › Settings menu ---------------------------------------------------------------------------------------

(not-modelled WEB-58@2863ff55cc01 "the menu: a standalone fact, cannot conflict")
(not-modelled WEB-59@08255a3b8c88 "a sheet's heading: a standalone fact, cannot conflict")
(not-modelled WEB-60@05ad8ffa1405 "a form's nav: a standalone fact, cannot conflict")
(clause WEB-130@9a147296403f (= event e-list-off) (plugin-fields faded-no-input))

; --- › General ---------------------------------------------------------------------------------------------

(not-modelled WEB-62@fb9b786e1855 "what the General sheet holds; how auth.json is saved is the authentications' model's")
(not-modelled WEB-63@4a8c337321b0 "the General sheet's JSON view: a standalone fact, cannot conflict")
(clause WEB-64@d732bcb773ee update (pull-install run))
(clause WEB-64@d732bcb773ee (and goes-on systemd (not program-gone)) (self restarts))
(clause WEB-64@d732bcb773ee (and goes-on systemd program-gone) (self stays) (report not-in-full))
(clause WEB-270@bd0792789e73 (and update step-fails) (self stays) (report step-output))
(clause WEB-241@61a4e754dd81 (and update off-loopback) (bind given))
(clause WEB-271@e6374e256032 (and goes-on (not systemd)) (report restart-by-hand) (self stays))
(clause WEB-236@872a1862401b (and goes-on systemd unit-running) (unit restarted))
(clause WEB-237@3ca563e72e11 (and goes-on (not unit-running)) (unit left))
(clause WEB-238@16574c51fc35 (and goes-on restart-fails) (report not-in-full))
(clause WEB-239@2e20e9ba0cb2 (and goes-on restart-fails (not program-gone)) (self restarts))
(waive redundancy WEB-239@2e20e9ba0cb2 "WEB-64 restarts the server under systemd wherever its unit's program exists: WEB-239 spells out that a unit's failed restart does not stop that")

; --- › Projects --------------------------------------------------------------------------------------------

(not-modelled WEB-65@b3b7c0910dd2 "the Projects sheet's layout: a standalone fact, cannot conflict")
(clause WEB-66@fa0c970f3c33 (and (= event e-del-project) (not has-sessions)) (deletes project-file-only))
(clause WEB-67@3bc46b944c45 (and (= event e-del-project) has-sessions) (deletes refused))
(clause WEB-68@a468e1fc71e0 (and (= event e-del-group) (not group-used)) (deletes group-and-settings))
(clause WEB-69@d0d00463f9f5 (and (= event e-del-group) group-used) (deletes refused))
(not-modelled WEB-70@94bce77076ae "what a group's row opens: a standalone fact, cannot conflict")
(not-modelled WEB-158@fd408cfa3019 "how a group's agent and profile are picked: a standalone fact, cannot conflict")
(not-modelled WEB-131@35655df7953a "what a project's row opens: a standalone fact, cannot conflict")

; --- › Agents ----------------------------------------------------------------------------------------------

(not-modelled WEB-71@8c20cf7147ee "the Agents sheet's sections: a standalone fact, cannot conflict")
(not-modelled WEB-159@28f3cf8dd282 "how profiles are edited: a standalone fact, cannot conflict")
(clause WEB-160@6edb0fb41803 (and (= event e-del-profile) profile-named) (profile-deletion refused) (refusal-lists groups))
(not-modelled WEB-72@b9e6944e248a "a sign-in's steps: a standalone fact, cannot conflict")
(not-modelled WEB-73@a1f32e308d25 "a sign-in's steps: a standalone fact, cannot conflict")
(not-modelled WEB-132@43361998763d "the running sessions' login: the agents' model's credentials, no outcome here")

; --- › Roles -----------------------------------------------------------------------------------------------

(not-modelled WEB-74@818c6a397307 "the Roles sheet and a role's form: a standalone fact, cannot conflict")
(not-modelled WEB-275@f04d5e7dafa6 "a plugin's switch in a role's form: a standalone fact, cannot conflict")
(clause WEB-186@7c7ca8b95e1a (and form takes-effort) (effort-entry dropdown-five))
(clause WEB-187@a77141c52d96 (and form takes-model) (model-entry dropdown-of-listed))
(clause WEB-189@300f03f4d79d (and form takes-model (not (= answer a-list))) (reason said) (model-change none))
(clause WEB-190@a2131f0d97c3 unlisted (selection none-with-note))
(clause WEB-191@d7e51d629742 (and unlisted (= event e-role-save)) (saved-model removed))

; --- SECURITY.md: Web UI › Settings menu › Roles -----------------------------------------------------------

(clause WEB-188@c35c7cae8227 (and form takes-model (= answer a-redirect)) (list-answer error) (location not-asked))
