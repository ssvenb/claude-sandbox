; Kept runs: what becomes of a run once its last session is deleted. FORMAL_MODEL.md says how this is read.
; A situation is one event for one run.

(sections
  "src/services/sessions/spec/REQUIREMENTS.md: Kept runs"
  "src/interfaces/driver/spec/REQUIREMENTS.md: The sweep")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Event ((last-session-deleted) (resumed) (sweep) (asked-for-good)))  ; asked-for-good: a driver asks for the deletion for good
(declare-const event Event)
(declare-const marked Bool)        ; the run is marked as deleted
(declare-const has-project Bool)
(declare-const view-good Bool)     ; the view of its project is there and no source of it failed last
(declare-const open-item Bool)     ; that view has an item that is not done on the run's branch
(declare-const child Bool)         ; a run that it started is there

(assert (=> (not has-project) (and (not view-good) (not open-item))))
(assert (=> (= event last-session-deleted) (not marked)))
(define-fun swept () Bool (and (= event sweep) marked))

; --- outcomes --------------------------------------------------------------------------------------------

(outcome mark (set cleared) (or (= event last-session-deleted) (and (= event resumed) marked)))
(outcome fate (kept deleted) (or swept (= event asked-for-good) (= event last-session-deleted)))
(outcome answer (done conflict) (= event asked-for-good))

; --- clauses ---------------------------------------------------------------------------------------------

(not-modelled SBX-17@238d0a66ac52 "what a record holds")
(not-modelled SBX-91@0233ce3082b0 "how the session ends whose deletion this is about")
(clause SVC-54@49604750bcfa (= event last-session-deleted) (mark set) (fate kept))
(clause SVC-66@bcbc77a389f4 (and (= event resumed) marked) (mark cleared))
(clause SVC-53@469aa4ef7507 (and (= event asked-for-good) marked) (fate deleted) (answer done))
(clause SVC-53@469aa4ef7507 (and (= event asked-for-good) (not marked)) (fate kept) (answer conflict))
(clause SVC-57@d64c6b831d21 (and swept (not open-item) (not child) (or view-good (not has-project))) (fate deleted))
(clause SVC-57@d64c6b831d21 (and (= event sweep) (not marked)) (fate kept))
(clause SVC-59@86d84af40b73 (and swept (or open-item child)) (fate kept))
(clause SVC-58@7965ec4952ec (and swept has-project (not view-good)) (fate kept))
