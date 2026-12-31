; The part of the model `small-plugins` of before step 6.1 that is `plugins/virtualization`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Plugins › virtualization"
  "REQUIREMENTS.md: Plugins › virtualization › The KVM broker"
  "REQUIREMENTS.md: Plugins › virtualization › The `kvm` command"
  "REQUIREMENTS.md: Plugins › virtualization › Reaching the VM"
  "REQUIREMENTS.md: Plugins › virtualization › The VM and its image"
  "REQUIREMENTS.md: Plugins › virtualization › The VM's end"
  "SECURITY.md: Plugins › virtualization")
; --- the situation: what a plugin is switched on for ------------------------------------------------------------

(declare-const docker Bool)          ; virtualization's `docker` is on
(declare-const kvm Bool)             ; virtualization's `kvm` is on
(declare-const sysbox Bool)          ; the host's Docker answers and lists sysbox-runc
(declare-const kvm-dev Bool)         ; the host has the character device /dev/kvm
(declare-const dockerd-fails Bool)   ; the sandbox's own Docker daemon exits, or does not answer within 30 s

(assert (=> dockerd-fails docker))
(declare-const resolver-fails Bool)  ; the resolver of the containers of the sandbox's own Docker does not start (VIRT-10, VIRT-11)
(assert (=> resolver-fails docker))
(declare-const other-stop Bool)
(declare-const image-built Bool)     ; the image of the VM's container is there, or is built (VIRT-17, VIRT-18)
(declare-const dev-opens Bool)       ; a container started as the VM's opens /dev/kvm (VIRT-13)
(declare-const forwards Bool)        ; that container forwards packets: root's Docker broker is an old one (VIRT-14)
(declare-const broker-starts Bool)   ; the KVM broker answers on its port within 30 s (VIRT-15)
; The host's checks for `kvm`, in the order they can be made: the device, the image, a container of it.
(define-fun checked () Bool (and kvm-dev image-built dev-opens (not forwards)))
(define-fun stops () Bool (or (and docker (not sysbox)) (and kvm (not (and checked broker-starts))) other-stop))
(define-fun up () Bool (not stops))   ; the run's container starts
(assert (=> dockerd-fails up))
(assert (=> resolver-fails up))

; --- the situation: the one thing that happens in a run with `kvm` on ------------------------------------------

(declare-datatype Op ((o-none) (o-up) (o-down) (o-status) (o-ssh)   ; what the agent runs
                      (o-session-end)                               ; the run's session ends
                      (o-broker-ends)                               ; the KVM broker ends while its run is open
                      (o-vm-ends)                                   ; the VM ends by itself
                      (o-tick)))                                    ; a beat of the broker's idle watch
(declare-const op Op)
(assert (=> (not (= op o-none)) (and kvm up)))
(declare-datatype Vm ((v-none) (v-coming) (v-up)))
(declare-const vm Vm)                ; the run's VM as it happens
(assert (=> (= op o-vm-ends) (not (= vm v-none))))
(assert (=> (= op o-tick) (= vm v-up)))
(declare-const idle-on Bool)         ; `idleMinutes` is not 0
(declare-const connected Bool)       ; an `ssh kvm` connection is open
(declare-const probe-due Bool)       ; a minute has gone since the last probe
(declare-const probe-login Bool)     ; the probe's login is taken
(declare-const procs Bool)           ; the agent has processes in the VM
(declare-const idle-full Bool)       ; no connection and none of the agent's processes for `idleMinutes`
(assert (=> idle-full (not connected)))
(assert (=> (and idle-full probe-due probe-login) (not procs)))   ; a probe that finds processes sets the minutes back
(define-fun probing () Bool (and (= op o-tick) idle-on (not connected) probe-due))
(define-fun idle-end () Bool (and (= op o-tick) idle-on idle-full))
(declare-const answers Bool)         ; the KVM broker answers at its address (VIRT-30)
(declare-const with-image Bool)      ; `kvm up --image`
(declare-const room Bool)            ; the broker finds a place for the VM as `kvm up` asks (VIRT-25)
(declare-const comes Bool)           ; the image is fetched and arrives whole in its time (VIRT-27)
(declare-const sum-size-ok Bool)     ; its size and SHA-256 are as they have to be (SEC-152)
(declare-const header-ok Bool)       ; it is a qcow2 image that SEC-153 lets pass
(declare-const own-image Bool)       ; the project's image is the plugin's own Debian 13
(declare-const login Bool)           ; the VM takes the broker's login in its time (VIRT-22)
(declare-const other-login Bool)     ; the start under way, for which a second `kvm up` waits, ends well (VIRT-24)
(declare-const ssh-silent Bool)      ; the VM's SSH port does not answer within 60 s (VIRT-32)

(define-fun cmd () Bool (or (= op o-up) (= op o-down) (= op o-status)))
(define-fun up-asks () Bool (and (= op o-up) answers))
(define-fun to-start () Bool (and up-asks (= vm v-none)))
(define-fun placed () Bool (and to-start room))
(define-fun arrived () Bool (and placed with-image comes))
(define-fun passes () Bool (and arrived sum-size-ok header-ok))
(define-fun boots () Bool (or passes (and placed (not with-image))))
(define-fun relays () Bool (and (= op o-ssh) answers (= vm v-up) (not ssh-silent)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------------

(outcome startup (stops) false)                          ; the run stops with an error message at its start

(outcome docker-daemon (own-under-sysbox) false)         ; the Docker the agent gets
(outcome dockerd-failure (warn-go-on) false)             ; a daemon that does not come up
(outcome resolver-warning (once-go-on none) (and docker up))  ; what the boot says of the resolver of that Docker's containers
(outcome kvm-device (none) (and kvm up))                 ; the host's devices in the agent's container
(outcome qemu (in-the-vms-image) false)                  ; where QEMU is
(outcome briefing (vm-and-command) false)                ; what the agent is told of `kvm`
(outcome vm-image (there) false)                         ; the image of the VM's container before the agent's container starts
(outcome kvm-broker (started) false)                     ; the run's KVM broker
(outcome kvm-exit (e0 e1 e3) (and cmd (not (and (= op o-up) (= vm v-coming))))) ; how `kvm` exits
(outcome vm-after (has none) (or (and up-asks (not (and (= vm v-coming) with-image))) (and (= op o-down) answers) (= op o-session-end) (= op o-broker-ends) (= op o-vm-ends) idle-end)) ; the run's VM afterwards
(outcome waiting-up (e1) false)                          ; how a `kvm up` exits that waits for a start which is ended
(outcome boots-by (kernel loader) boots)                 ; how the VM boots
(outcome qemu-starts (no) false)                         ; an image that is refused, one that does not come, no place
(outcome image-left (none) false)                        ; what of the image is left then
(outcome guest-kvm (none) boots)                         ; KVM in the VM
(outcome qemu-bound (memory-and-2-gib-one-arena) boots)  ; QEMU's address space
(outcome image-seen-by (the-vms-container-alone) false)  ; who reads an image of the agent's, and who fetches it
(outcome ssh (relayed fails) (= op o-ssh))               ; `ssh kvm`
(outcome disk (removed) false)                           ; the disk of a VM that ended with its container's program there
(outcome place (free) false)                             ; the VM's place on the host
(outcome probe-count (some none) probing)                ; what the idle watch's probe counts
(outcome last-end (kept) false)                          ; why the last VM ended, for `kvm status`
(outcome inside-limits (none-relied-on) false)           ; limits inside the container with Docker on

; --- REQUIREMENTS.md: Plugins › virtualization ------------------------------------------------------------------

(not-modelled VIRT-01@3e626489faee "when the plugin runs: PLG-04 and PLG-05 in the configuration's model, whatever the role")
(clause VIRT-02@ffa4832d8ddd (and docker up) (docker-daemon own-under-sysbox))
(clause VIRT-03@6701fedf94ca (and docker (not sysbox)) (startup stops))
(not-modelled VIRT-10@c8a9be1af06f "what names a container inside the sandbox resolves: a standalone fact, no outcome of a start")
(clause VIRT-11@0f18a3b8bfc7 resolver-fails (resolver-warning once-go-on) (docker-daemon own-under-sysbox))
(clause VIRT-11@0f18a3b8bfc7 (and docker up (not resolver-fails)) (resolver-warning none))
(clause VIRT-08@cc34a2567b54 dockerd-fails (dockerd-failure warn-go-on))
(clause VIRT-05@ba97e36081b7 (and kvm up) (kvm-device none))
(clause VIRT-07@405266c9b187 (and kvm up) (qemu in-the-vms-image))
(clause VIRT-06@44bdc64acbf3 (and kvm (not kvm-dev)) (startup stops))
(clause VIRT-09@3131466b30f8 (and kvm up) (briefing vm-and-command))

; --- REQUIREMENTS.md: Plugins › virtualization › The KVM broker -------------------------------------------------

(clause VIRT-12@fc1050eca0fc (and kvm checked (=> docker sysbox) (not other-stop)) (kvm-broker started))
(clause VIRT-13@71981dd4e2d6 (and kvm kvm-dev image-built (not dev-opens)) (startup stops))
(clause VIRT-14@02c9883ce1fe (and kvm kvm-dev image-built dev-opens forwards) (startup stops))
(clause VIRT-15@b1b9feb829c2 (and kvm checked (not broker-starts)) (startup stops))
(not-modelled VIRT-16@75f1cd2f17a4 "which settings file each setting is read from, and their defaults: the situation's variables, not an outcome")
(clause VIRT-17@e6d4970cbeda (and kvm up) (vm-image there))
(clause VIRT-18@9521920becf6 (and kvm (not image-built)) (startup stops))

; --- REQUIREMENTS.md: Plugins › virtualization › The `kvm` command ----------------------------------------------

(not-modelled VIRT-19@f211ca9f792c "a command on the agent's PATH: a standalone fact, cannot conflict")
(clause VIRT-20@3ddf3e773af1 (and placed (not with-image) login) (kvm-exit e0) (vm-after has))
(clause VIRT-21@1ca9ae8bf0ef (and passes login) (kvm-exit e0) (vm-after has))
(clause VIRT-22@11efd17d94d7 (and boots (not login)) (kvm-exit e1) (vm-after none))
(not-modelled VIRT-23@f7974ec84f62 "what kvm up prints while it goes on: no outcome of its end")
(clause VIRT-24@fd319adcd12a (and up-asks (= vm v-up) (not with-image)) (kvm-exit e0) (vm-after has))
(clause VIRT-24@fd319adcd12a (and up-asks (= vm v-up) with-image) (kvm-exit e1) (vm-after has))
(clause VIRT-24@fd319adcd12a (and up-asks (= vm v-coming) with-image) (kvm-exit e1))
(clause VIRT-24@fd319adcd12a (and up-asks (= vm v-coming) (not with-image) other-login) (kvm-exit e0) (vm-after has))
(clause VIRT-24@fd319adcd12a (and up-asks (= vm v-coming) (not with-image) (not other-login)) (vm-after none))
(clause VIRT-25@9bdc0b8d8ae9 (and to-start (not room)) (kvm-exit e3) (vm-after none) (qemu-starts no))
(clause VIRT-26@7e47bdc92bd8 (and arrived (not (and sum-size-ok header-ok))) (kvm-exit e1) (vm-after none) (image-left none))
(clause VIRT-27@486ed35a8379 (and placed with-image (not comes)) (kvm-exit e1) (vm-after none) (qemu-starts no) (image-left none))
(clause VIRT-28@84b15eb07cf0 (and (= op o-down) answers) (kvm-exit e0) (vm-after none))
(clause VIRT-28@84b15eb07cf0 (and (= op o-down) answers (= vm v-coming)) (waiting-up e1))
(clause VIRT-29@878654cca14d (and (= op o-status) answers) (kvm-exit e0))
(clause VIRT-30@cd60b5a65084 (and cmd (not answers)) (kvm-exit e1))

; --- REQUIREMENTS.md: Plugins › virtualization › Reaching the VM ------------------------------------------------

(clause VIRT-31@8bfd9558293d relays (ssh relayed))
(clause VIRT-32@a778cafb62d1 (and (= op o-ssh) (or (not answers) (not (= vm v-up)) ssh-silent)) (ssh fails))

; --- REQUIREMENTS.md: Plugins › virtualization › The VM and its image -------------------------------------------

(not-modelled VIRT-33@fc2eda9e11d8 "a property of every VM's disk: cannot conflict")
(clause VIRT-34@250dc7883939 (and placed (not with-image) own-image) (boots-by kernel))
(clause VIRT-35@b1043fa549c6 (and boots (or with-image (not own-image))) (boots-by loader))
(not-modelled VIRT-36@8eaf9afc5146 "what an image must hold: a precondition, not the sandbox's behaviour")

; --- REQUIREMENTS.md: Plugins › virtualization › The VM's end ---------------------------------------------------

(clause VIRT-37@c2d1de915710 (= op o-session-end) (vm-after none))
(clause VIRT-38@a8f09c3777ea (= op o-broker-ends) (vm-after none) (place free))
(clause VIRT-39@7604d1251fa5 (= op o-vm-ends) (vm-after none) (last-end kept))
(clause VIRT-39@7604d1251fa5 (and (= op o-vm-ends) (= vm v-coming)) (waiting-up e1))
(clause VIRT-42@36a0b0f3b264 idle-end (vm-after none))
(clause VIRT-43@c667829f91b0 (and probing probe-login procs) (probe-count some) (vm-after has))
(clause VIRT-43@c667829f91b0 (and probing (not (and probe-login procs))) (probe-count none))
(clause VIRT-40@cb5a9e543075 (or (= op o-vm-ends) idle-end (and (= op o-down) answers (not (= vm v-none)))) (disk removed))
(clause VIRT-41@bd42540055b3 (= op o-session-end) (place free))

; --- SECURITY.md: Plugins › virtualization ----------------------------------------------------------------------

(clause VIRT-04@38257186c5d3 (and docker up) (inside-limits none-relied-on))
(not-modelled SEC-149@48892f1ac0bf "what every VM's container is started with: a standalone fact, cannot conflict")
(not-modelled SEC-150@a9c032366bfe "at which address the VM's container listens: a standalone fact, cannot conflict")
(not-modelled SEC-151@8de7a1dbc853 "who may have the program in the VM's container act: a standalone fact, cannot conflict")
(clause SEC-152@8ea1e11f3915 (and arrived (not sum-size-ok)) (qemu-starts no))
(clause SEC-153@63dba54cdd31 (and arrived sum-size-ok (not header-ok)) (qemu-starts no))
(clause SEC-154@bd0e4e1f94a2 boots (qemu-bound memory-and-2-gib-one-arena))
(clause SEC-155@dd4f87e7a994 (and placed with-image) (image-seen-by the-vms-container-alone))
(clause SEC-156@a6ca462bf538 boots (guest-kvm none))
(not-modelled SEC-157@f4de916d19bb "where the two login keys are made and stay: a standalone fact, cannot conflict")
(not-modelled SEC-158@5d1885b45338 "whose host key ssh kvm accepts: a standalone fact, cannot conflict")
