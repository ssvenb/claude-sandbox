; install.sh: one call of it. FORMAL_MODEL.md says how this is read.
; A situation is how it is called and what the host is like. "Stops" is an error message and exit status 1 (LOG-02).

(sections
  "REQUIREMENTS.md: Installation and running › install.sh"
  "REQUIREMENTS.md: Installation and running › Export and import"
  "REQUIREMENTS.md: Installation and running › The migration script")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Mode ((install) (dev) (export) (import)))
(declare-const mode Mode)
(declare-const root Bool)
(declare-const user-ok Bool)          ; --user names a user of the host other than root
(declare-const options-ok Bool)       ; every option is declared and has a value that is allowed
(declare-const old-version Bool)      ; the version before this design is installed
(declare-const engine-change Bool)    ; Docker or Sysbox has to be installed or restarted
(declare-const others-run Bool)       ; containers run that are not the stack's
(declare-const range-clash Bool)      ; the address range overlaps a route of the host
(declare-const other-name Bool)       ; the sandbox there is another user's
(declare-const agreed Bool)           ; --yes, or the user agrees
(declare-const all-ready Bool)        ; every container says within 60 s that it is ready
(declare-const as-it-was Bool)        ; the same options on a host that is as the last whole run left it
(declare-const import-ok Bool)        ; the file holds nothing that a save would refuse

(define-fun called-well () Bool (and options-ok (or (= mode dev) (and root user-ok))))
(define-fun goes-on () Bool
  (and (= mode install) called-well (not old-version) (not (and engine-change others-run)) (not range-clash) (not (and other-name (not agreed)))))
(assert (=> as-it-was (and (not engine-change) (not other-name) (not old-version) (not range-clash) all-ready)))

; --- outcomes --------------------------------------------------------------------------------------------

(outcome host (changed unchanged) true)
(outcome status (s0 s1) (not (and (= mode install) goes-on as-it-was)))

; --- clauses ---------------------------------------------------------------------------------------------

(not-modelled INST-08@ebea3ab901c4 "what the host needs, which install.sh brings")
(clause INST-10@1910cccd64e1 (and (not (= mode dev)) (not (and root user-ok))) (host unchanged) (status s1))
(clause INST-61@9d3a7ef73e03 (not options-ok) (host unchanged) (status s1))
(clause INST-167@e9b0616baf15 (and goes-on (not as-it-was)) (host changed))
(clause INST-168@9695da95deb4 (and goes-on all-ready) (status s0))
(clause INST-168@9695da95deb4 (and goes-on (not all-ready)) (status s1))
(clause INST-108@d54f8d4819d1 (and (= mode install) called-well engine-change others-run) (host unchanged) (status s1))
(clause INST-18@72ea17e98c08 (and goes-on as-it-was) (host unchanged))
(not-modelled INST-161@163469528775 "which value an option has that is not given")
(not-modelled INST-26@bb6a79fab549 "what the compose file holds")
(clause INST-144@17c3e992cfaa (and (= mode install) called-well range-clash) (host unchanged) (status s1))
(not-modelled INST-169@d44b23f23fdf "how containers reach the internet")
(not-modelled STK-16@e495cae7838d "what containers trust")
(clause INST-170@86c348e08b6d (and (= mode dev) called-well) (host changed) (status s0))
(clause STK-18@ad0ec1987525 (and (= mode install) called-well other-name (not agreed)) (host unchanged) (status s1))
(not-modelled INST-158@05302ad9c5ec "which units there are")

(clause CFG-31@5dd9143f3bce (and (= mode export) called-well) (host changed) (status s0))
(clause CFG-30@e09c9c5f9586 (and (= mode import) called-well import-ok) (host changed) (status s0))
(clause CFG-32@0851e7133511 (and (= mode import) called-well (not import-ok)) (host unchanged) (status s1))

(not-modelled MIG-28@b2e1ffef2609 "another program")
(clause MIG-29@019f166ba0f6 (and (= mode install) called-well old-version) (host unchanged) (status s1))
