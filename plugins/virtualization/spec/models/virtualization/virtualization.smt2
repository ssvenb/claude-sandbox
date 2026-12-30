; The part of the model `small-plugins` of before step 6.1 that is `plugins/virtualization`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Plugins › virtualization"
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
(declare-const kvm-closed Bool)      ; the agent user cannot open /dev/kvm for reading and writing at the boot (VIRT-12)
(assert (=> kvm-closed kvm))
(declare-const other-stop Bool)
(define-fun stops () Bool (or (and docker (not sysbox)) (and kvm (not kvm-dev)) other-stop))
(define-fun up () Bool (not stops))   ; the run's container starts
(assert (=> dockerd-fails up))
(assert (=> resolver-fails up))
(assert (=> kvm-closed up))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------------

(outcome startup (stops) false)                          ; the run stops with an error message at its start

(outcome docker-daemon (own-under-sysbox) false)         ; the Docker the agent gets
(outcome dockerd-failure (warn-go-on) false)             ; a daemon that does not come up
(outcome resolver-warning (once-go-on none) (and docker up))  ; what the boot says of the resolver of that Docker's containers
(outcome kvm-device (passed none) up)                    ; /dev/kvm in the container
(outcome qemu (shipped) false)                           ; QEMU in the image
(outcome kvm-briefing (given) false)                     ; the agent's briefing on KVM and QEMU
(outcome kvm-access (by-group by-host-entry warn-go-on) (and kvm up))  ; how the agent user opens /dev/kvm, or that it cannot
(outcome inside-limits (none-relied-on) false)           ; limits inside the container with Docker on

; --- REQUIREMENTS.md: Plugins › virtualization ------------------------------------------------------------------

(not-modelled VIRT-01@3e626489faee "when the plugin runs: PLG-04 and PLG-05 in the configuration's model, whatever the role")
(clause VIRT-02@ffa4832d8ddd (and docker up) (docker-daemon own-under-sysbox))
(clause VIRT-03@6701fedf94ca (and docker (not sysbox)) (startup stops))
(not-modelled VIRT-10@c8a9be1af06f "what names a container inside the sandbox resolves: a standalone fact, no outcome of a start")
(clause VIRT-11@0f18a3b8bfc7 resolver-fails (resolver-warning once-go-on) (docker-daemon own-under-sysbox))
(clause VIRT-11@0f18a3b8bfc7 (and docker up (not resolver-fails)) (resolver-warning none))
(clause VIRT-08@cc34a2567b54 dockerd-fails (dockerd-failure warn-go-on))
(clause VIRT-05@cc4779acc77d (and kvm up) (kvm-device passed))
(clause VIRT-07@9e5da23f4bab (and kvm up) (qemu shipped))
(clause VIRT-06@44bdc64acbf3 (and kvm (not kvm-dev)) (startup stops))
(clause VIRT-09@0a9677190bb5 (and kvm up) (kvm-briefing given))
(clause VIRT-09@0a9677190bb5 (and kvm up (not docker) (not kvm-closed)) (kvm-access by-group))
(clause VIRT-09@0a9677190bb5 (and kvm up docker (not kvm-closed)) (kvm-access by-host-entry))
(clause VIRT-12@4fe241769c7f kvm-closed (kvm-access warn-go-on))

; --- SECURITY.md: Plugins › virtualization ----------------------------------------------------------------------

(clause VIRT-04@38257186c5d3 (and docker up) (inside-limits none-relied-on))
(clause VIRT-13@c5b3420370af (and (not kvm) up) (kvm-device none))
