; The web UI's settings' model (SPEC-42): the project settings form and the settings menu with its General,
; Projects, Agents and Roles sheets, as clauses "condition over situation variables → outcome values".
; FORMAL_MODEL.md says how it is read.
;
; A situation is one action in the settings, with what it finds:
;   - a settings file saved: whether every declared value is of its type, whether a setting of type `role`
;     or a list of roles names a role roles.json does not hold, and, for a role, whether it sets a project
;     group's model the agent's readable list lacks and roles.json does not already hold;
;   - a project, a project group, an agent profile or a role deleted: what still uses it;
;   - Update and restart: whether pulling main and install.sh succeed, whether the server runs under
;     systemd and can read its own cgroup, which --bind it listens on, and one other unit a driver
;     declares: running or not, and its restart; and whether the program the server's own unit runs is
;     gone after the update;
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

(declare-datatype Event ((e-save) (e-del-project) (e-del-group) (e-del-profile) (e-del-role) (e-update)
                         (e-role-form) (e-role-save) (e-list-off)))
(declare-const event Event)

; A settings file saved.
(declare-const typed-ok Bool)        ; every declared value is of its type (WEB-55)
(declare-const role-missing Bool)    ; a setting of type role, or a list of roles, names a role roles.json does not hold (WEB-185)
(declare-const model-unlisted Bool)  ; a role's model for a group: the agent's list could be read and lacks it,
                                     ; and it is not the one roles.json already holds for that role and group (WEB-281)
(declare-const triggers-bad Bool)    ; a role's triggers is not a list of objects of exactly a non-empty event and message (WEB-327)
(define-fun save () Bool (= event e-save))
(define-fun saved () Bool (and save typed-ok (not role-missing) (not model-unlisted) (not triggers-bad)))

; Deleting.
(declare-const has-sessions Bool)    ; the project has sessions
(declare-const group-used Bool)      ; the group still contains a project or a role
(declare-const profile-named Bool)   ; a group's agentProfile names the profile
(declare-const role-named Bool)      ; another role's setting of type role or list of roles names the role (WEB-279)

; Update and restart.
(declare-const step-fails Bool)      ; pulling main or install.sh fails
(declare-const systemd Bool)         ; the server runs under systemd
(declare-datatype Bind ((b-v4) (b-v6) (b-localhost) (b-other)))   ; its --bind: 127.0.0.1, ::1, localhost, any other
(declare-const listen Bind)
(define-fun off-loopback () Bool (= listen b-other))   ; ::1 is loopback (WEB-241)
(declare-const no-cgroup Bool)       ; it cannot read its own cgroup: which unit it runs in is unknown (WEB-280)
(declare-const unit-running Bool)    ; another unit a driver declares runs (as a user unit)
(declare-const restart-fails Bool)   ; restarting it is refused or fails
(declare-const program-gone Bool)    ; the program the server's own unit's ExecStart runs no longer exists (WEB-64)
(assert (=> (not systemd) (not program-gone)))   ; no unit of its own without systemd
(assert (=> (not systemd) (not unit-running)))   ; without systemd no unit runs (WEB-237)
(assert (=> (not unit-running) (not restart-fails)))
(assert (=> step-fails (not restart-fails)))     ; no unit is restarted after a failed step
(assert (=> no-cgroup systemd))                  ; a cgroup to read only under systemd
(assert (=> no-cgroup (not restart-fails)))      ; no unit's restart is tried (WEB-280)
(assert (=> no-cgroup (not program-gone)))       ; no unit of its own it knows of
(define-fun update () Bool (= event e-update))
(define-fun goes-on () Bool (and update (not step-fails)))

; A role form's section for a project group.
(declare-const takes-model Bool)     ; the group's agent takes a model (SET-77)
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
(outcome names-role (named) false)                    ; a refusal names the role
(outcome names-model (named) false)                   ; a refusal names the model and the group
(outcome names-trigger (named) false)                 ; a refusal names the setting and each entry at fault
(outcome kept (unknown-keys) false)                  ; what the form has no control for
(outcome next-session (reads-file) false)
(outcome deletes (project-file-only group-and-settings refused) (or (= event e-del-project) (= event e-del-group)))
(outcome profile-deletion (refused) false)
(outcome role-deletion (deleted) false)
(outcome others-settings (as-they-are) false)  ; the settings of the roles that name it
(outcome refusal-lists (groups) false)
(outcome pull-install (run) false)                   ; pulling main and running install.sh
(outcome bind (given none) update)                   ; install.sh's --bind
(outcome unit (restarted left) goes-on)              ; the other unit
(outcome self (restarts stays) update)               ; the server itself
(outcome report (not-in-full step-output restart-by-hand) false)
(outcome by-hand (server-and-units) false)          ; what the report says is to be restarted by hand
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
(not-modelled WEB-146@a010eddd1c48 "how a list of roles is drawn, a role no longer there included: a standalone fact, cannot conflict")
(not-modelled WEB-184@b48003774c26 "how a role setting is drawn, a role no longer there included: a standalone fact, cannot conflict")
(clause WEB-185@bafb5999911a (and save role-missing) (write refused) (names-role named))
(clause WEB-279@f6ce7cffd996 (and (= event e-del-role) role-named) (role-deletion deleted) (others-settings as-they-are))
(not-modelled WEB-156@1750fc418b05 "how a list defaulting to all is drawn and saved: a standalone fact, cannot conflict")

; --- › Settings menu ---------------------------------------------------------------------------------------

(not-modelled WEB-58@2863ff55cc01 "the menu: a standalone fact, cannot conflict")
(not-modelled WEB-59@08255a3b8c88 "a sheet's heading: a standalone fact, cannot conflict")
(not-modelled WEB-60@05ad8ffa1405 "a form's nav: a standalone fact, cannot conflict")
(clause WEB-130@9a147296403f (= event e-list-off) (plugin-fields faded-no-input))

; --- › General ---------------------------------------------------------------------------------------------

(not-modelled WEB-62@fb9b786e1855 "what the General sheet holds; how auth.json is saved is the authentications' model's")
(not-modelled WEB-63@4a8c337321b0 "the General sheet's JSON view: a standalone fact, cannot conflict")
(not-modelled WEB-309@1067edbcccbb "defaultRole, a role setting of the General sheet: its saving is WEB-185's, its effect the sessions' model's")
(clause WEB-64@ddd75f01c4a6 update (pull-install run))
(clause WEB-64@ddd75f01c4a6 (and goes-on systemd (not no-cgroup) (not program-gone)) (self restarts))
(clause WEB-64@ddd75f01c4a6 (and goes-on systemd (not no-cgroup) program-gone) (self stays) (report not-in-full))
(clause WEB-270@bd0792789e73 (and update step-fails) (self stays) (report step-output))
(clause WEB-241@9bd4fc4ca00b (and update off-loopback) (bind given))
(clause WEB-241@9bd4fc4ca00b (and update (not off-loopback)) (bind none))
(clause WEB-271@e6374e256032 (and goes-on (not systemd)) (report restart-by-hand) (self stays))
(clause WEB-236@13d1f7847a72 (and goes-on systemd (not no-cgroup) unit-running) (unit restarted))
(clause WEB-237@3ca563e72e11 (and goes-on (not unit-running)) (unit left))
(clause WEB-238@16574c51fc35 (and goes-on restart-fails) (report not-in-full))
(clause WEB-239@2e20e9ba0cb2 (and goes-on restart-fails (not program-gone)) (self restarts))
(waive redundancy WEB-239@2e20e9ba0cb2 "WEB-64 restarts the server under systemd wherever its unit's program exists: WEB-239 spells out that a unit's failed restart does not stop that")
(clause WEB-280@1db370c465a4 (and goes-on no-cgroup) (unit left) (self stays) (report not-in-full) (by-hand server-and-units))

; --- › Projects --------------------------------------------------------------------------------------------

(not-modelled WEB-65@b3b7c0910dd2 "the Projects sheet's layout: a standalone fact, cannot conflict")
(not-modelled WEB-293@1ec909aa0349 "what an added project's file holds (its repo under `repo`, no plugin switched on): a standalone fact, cannot conflict")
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
(not-modelled WEB-72@848f545fcbf2 "a sign-in's steps: a standalone fact, cannot conflict")
(not-modelled WEB-73@a1f32e308d25 "a sign-in's steps: a standalone fact, cannot conflict")
(not-modelled WEB-132@43361998763d "the running sessions' login: the agents' model's credentials, no outcome here")

; --- › Roles -----------------------------------------------------------------------------------------------

(not-modelled WEB-74@8ccd0d9c8fd2 "the Roles sheet and a role's form: a standalone fact, cannot conflict")
(not-modelled WEB-326@b401bf58b183 "how a role's triggers are edited and which event names are offered: a standalone fact, cannot conflict")
(clause WEB-327@7ccb352f7407 (and save triggers-bad) (write refused) (names-trigger named))
(not-modelled WEB-275@9863866aba67 "a plugin's switch and the orchestrates switch in a role's form: a standalone fact, cannot conflict")
(clause WEB-186@7c7ca8b95e1a (and form takes-effort) (effort-entry dropdown-five))
(clause WEB-187@ad080c6d86cf (and form takes-model) (model-entry dropdown-of-listed))
(clause WEB-189@300f03f4d79d (and form takes-model (not (= answer a-list))) (reason said) (model-change none))
(clause WEB-190@a2131f0d97c3 unlisted (selection none-with-note))
(clause WEB-191@d7e51d629742 (and unlisted (= event e-role-save)) (saved-model removed))
(clause WEB-281@c7b1c5fe41d7 (and save model-unlisted) (write refused) (names-model named))

; --- SECURITY.md: Web UI › Settings menu › Roles -----------------------------------------------------------

(clause WEB-188@c35c7cae8227 (and form takes-model (= answer a-redirect)) (list-answer error) (location not-asked))
