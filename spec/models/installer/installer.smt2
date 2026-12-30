; The installer's model (SPEC-09): install-host.sh and install.sh, one run of either, as clauses
; "condition over situation variables → outcome values". FORMAL_MODEL.md says how it is read.
;
; A situation is one run: which script, what it is given, what the host is like before it, and,
; for a re-run, what the previous run left (a re-run is the previous run's facts plus this run's).
; An outcome is what the run does to one thing; a clause demands values of outcomes. Where a
; requirement's response is an action ("install", "register"), its clause applies where the action
; changes something: installing what is installed already is meeting it, not a change.
;
; The order of the scripts' steps is the requirements' own: a requirement that applies "in a run that
; none of INST-a, INST-b has stopped" says those stops come before it. Where a requirement says "up to
; the first error that stops it" and the requirements give no order, its clause excludes every stop
; (the model cannot tell which come first); "and go on" says the requirement's own trigger stops
; nothing, so it demands no outcome of the run's end.
;
; The host of the model is one without an installation of the default branch's version of before the
; restructuring: on such a one both scripts stop before they change anything (MIG-02, MIG-03, exempt).

(sections
  "REQUIREMENTS.md: Installation and running › install-host.sh"
  "REQUIREMENTS.md: Installation and running › install.sh"
  "drivers/web/spec/REQUIREMENTS.md: Installation and running › install.sh"
  "REQUIREMENTS.md: Installation and running › Drivers"
  "drivers/cli/spec/REQUIREMENTS.md: Installation and running › Drivers"
  "REQUIREMENTS.md: Installation and running › Drivers › Systemd units"
  "REQUIREMENTS.md: Installation and running › The host services' environment"
  "REQUIREMENTS.md: Installation and running › Docker's build cache"
  "SECURITY.md: Installation and running › The host services' environment"
  "SECURITY.md: Installation and running › install-host.sh"
  "drivers/web/spec/SECURITY.md: Installation and running › install.sh")

; --- the situation ---------------------------------------------------------------------------------------

(declare-datatype Script ((install-host) (install-sh)))
(declare-const script Script)
(define-fun ih () Bool (= script install-host))
(define-fun is () Bool (= script install-sh))

; Shared by both scripts.
(declare-const root Bool)            ; run as root
(declare-const manifest-bad Bool)    ; a driver's manifest is not valid JSON or does not match the schema
(declare-const containers Bool)      ; containers other than the services' are running (INST-15, INST-39, INST-41, INST-108)

; /etc/docker/daemon.json: what it keeps of the build cache (no file, or an empty one, keeps the default, less than 40 GB).
(declare-datatype Cache ((low) (enough) (gc-off) (unreadable)))
(declare-const cache Cache)
(define-fun daemon-bad () Bool (= cache unreadable))  ; more than whitespace, and not valid JSON or not a JSON object (empty: no settings, low)

; install-host.sh's.
(declare-const user-root Bool)       ; --user names root, a user whose uid is 0 (INST-10)
(declare-const no-python3 Bool)      ; the host has no python3
(declare-const tools-missing Bool)   ; the host lacks git, jq, curl, python3 or Docker, or, where it has /dev/kvm, setfacl
(declare-const pin Bool)             ; --sysbox-version VERSION --sysbox-sha256 HASH
(declare-const sysbox-ok Bool)       ; Sysbox is installed (with pin: the pinned version)
(declare-const sysbox-half Bool)     ; the package manager has Sysbox's package as begun, not as installed (INST-153)
(declare-const cut-short Bool)       ; the run before was cut short (INST-154)
(declare-const services-gone Bool)   ; it had removed the services' containers and not brought them up again
(declare-const remove-group Bool)    ; --remove-from-docker-group
(declare-const in-group Bool)        ; NAME is in the docker group
(declare-const systemd Bool)         ; systemd runs
(declare-const services-run Bool)    ; the services' containers are running (STK-01)
(declare-datatype Docker ((d-runs) (d-failed) (d-stopped)))
(declare-const docker Docker)        ; Docker's unit before the run: it runs (or gets installed), systemd says it has failed, or somebody stopped it
(declare-const start-fails Bool)     ; a start of Docker that install-host.sh asks for does not succeed (INST-149)
(declare-const engine-old Bool)       ; Docker Engine is older than 28.0 (INST-146)
(declare-const range-bad Bool)        ; --network-range gives no range allowed, or the range overlaps a route of the host but those of a prefix of /0 or /1 (its default one, a VPN's two halves) and the sandbox's own networks' (INST-145)
(declare-const kvm-dev Bool)          ; the host has the character device /dev/kvm (INST-165)
(declare-const kvm-range Bool)        ; /etc/subuid gives sysbox a range that holds NAME's uid, once the run is done with Sysbox (INST-167)
(declare-const kvm-there Bool)        ; the entry on /dev/kvm and its udev rule are there already, as INST-165 and INST-166 have them
(declare-const kvm-earlier Bool)      ; an entry of an earlier run's is there that is not the one INST-165 gives now
(declare-const ih-rerun Bool)        ; INST-18's re-run: same arguments, host unchanged since a run with status 0

; install.sh's.
(declare-const help Bool)            ; --help
(declare-const lacks-host-tool Bool) ; the host lacks git, jq, curl, docker or python3
(declare-const skip-unknown Bool)    ; --skip names no driver under drivers/
(declare-const dup-declared Bool)    ; two drivers declare one launcher or flag, or a driver one of install.sh's own
(declare-const bad-arg Bool)         ; an argument neither install.sh's own nor a driver's flag, two flags that exclude each other, or --env with a variable that is not set
(declare-const hook-fails Bool)      ; a driver's install hook exits with a status other than 0
(declare-const dev Bool)             ; --dev
(declare-const dev-present Bool)     ; the test tools are installed already
(declare-const no-launchers Bool)    ; --no-launchers
(declare-const launchers-linked Bool) ; the launchers are linked already, to this checkout
(declare-const env-current Bool)     ; the stack's environment file says what this run would hand over
(declare-const env-newline Bool)     ; a value install.sh would put into the environment file has a line break
; One driver stands for each with a container in the stack and flags, the one that is published; that of run.sh adds nothing the model asks about.
(declare-const web-skipped Bool)     ; --skip web
(declare-const web-flag Bool)        ; a flag that this driver declares is given
(declare-const bind Bool)            ; the flag that publishes it at HOST, without a login
(declare-const prev-bind Bool)       ; the last run that passed its checks was given that flag
(declare-const port-given Bool)      ; the flag that says at which port
(declare-const sign-in Bool)         ; the flag that publishes it behind a sign-in
(declare-const prev-sign-in Bool)    ; the last run that passed its checks was given that one
(declare-const rerun Bool)           ; INST-25's re-run: same arguments, checkout, environment, unchanged host since a run with status 0

(assert (=> (or bind sign-in port-given) web-flag))
(assert (=> (and bind sign-in) bad-arg))   ; INST-61: flags that exclude each other
(assert (not (and prev-bind prev-sign-in)))
(assert (=> (not (= docker d-runs)) (and (not containers) (not services-run))))  ; no container without Docker
(assert (=> no-python3 tools-missing))
(assert (=> sysbox-half (not sysbox-ok)))
(assert (=> services-gone (and cut-short (not services-run))))
(assert (=> kvm-there (and kvm-dev kvm-range)))
(assert (=> kvm-earlier kvm-dev))

; --- install-host.sh: where its steps are reached ----------------------------------------------------------

; INST-12, INST-14, INST-39, INST-144 run "in a run as root that none of INST-10, INST-59, INST-145 and
; INST-146 has stopped";
; INST-59 says a host without python3 gets its packages before their checks.
; ih-manifests-pass: neither INST-10 nor INST-59 has stopped it; ih-checks-pass: nor INST-145 and INST-146.
(define-fun ih-manifests-pass () Bool (and ih root (not user-root) (not manifest-bad)))
(define-fun ih-checks-pass () Bool (and ih-manifests-pass (not engine-old) (not range-bad)))
(define-fun ih-reaches-packages () Bool (and ih root (not user-root) (or no-python3 (not manifest-bad))))
; Sysbox comes after those four alone: INST-12 installs it in a run none of them has stopped, so INST-11's
; "up to the first error that stops it" holds Sysbox back for those four only.
; A run no error stops.
(define-fun ih-no-stop () Bool (and ih-checks-pass (not daemon-bad)))

; INST-165, INST-167: the entry on /dev/kvm, in a run that INST-104 has not stopped either.
(define-fun ih-kvm () Bool (and ih-no-stop kvm-dev))

; INST-150: a Docker that has failed, which no change of daemon.json has started anew.
(define-fun ih-starts-docker () Bool (and ih-checks-pass (= docker d-failed) (or (= cache enough) (= cache gc-off))))

; INST-18's re-run: the previous run, with the same arguments on this unchanged host, exited 0, so
; none of its stops applied, and it did what the requirements say: what it would change is as it left it,
; but for a Docker that did not start again (INST-149), which ends with status 0 too.
(assert (=> ih-rerun (and ih ih-no-stop (not cut-short)
  (or sysbox-ok containers)
  (or (not (= cache low)) containers)
  (=> remove-group (not in-group))
  (=> (and kvm-dev kvm-range) kvm-there)
  (not kvm-earlier)
  (not tools-missing))))

; --- install.sh: where its steps are reached ---------------------------------------------------------------

; The stops of INST-21, INST-53, INST-59, INST-60, INST-61, which INST-27, INST-29, INST-30,
; INST-88, INST-102, INST-109 name as coming before them.
(define-fun is-checks-pass () Bool
  (and is (not help) (not lacks-host-tool) (not skip-unknown)
       (not manifest-bad) (not dup-declared) (not bad-arg)))
; INST-19: run as NAME without root and without --help, up to the first error that stops it; a
; driver's launchers are linked after its hook (INST-65).
(define-fun web-reached () Bool (and is (not root) is-checks-pass (not env-newline) (not hook-fails) (not web-skipped)))
; Every stop of install.sh.
(define-fun is-no-stop () Bool (and is-checks-pass (not env-newline) (not hook-fails)))
(define-fun installs-web () Bool web-reached)
(define-fun web-applies () Bool (and is-checks-pass (not web-skipped)))

; INST-25's re-run: the previous run, with the same arguments, checkout and environment on this
; unchanged host, exited 0, so none of its stops applied, and what it set up is as it left it.
(assert (=> rerun (and is is-no-stop (not root) (not help)
  (= prev-bind bind)
  (= prev-sign-in sign-in)
  (=> dev dev-present)
  env-current
  (=> (not no-launchers) launchers-linked))))
(assert (=> (not is) (not rerun)))
(assert (=> (not ih) (not ih-rerun)))

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -----------------------------------------------------

; install-host.sh
(outcome packages (installed as-was) (and ih-reaches-packages tools-missing))
(outcome sysbox (installed as-was) (and ih-checks-pass (not sysbox-ok)))
(outcome sysbox-version (pinned) false)
(outcome sysbox-said (left-as-is) false)
(outcome sysbox-runtime (listed) false)       ; Docker lists the runtime after the run
(outcome broker (of-this-run) false)          ; the code and the unit the Docker broker runs with
(outcome daemon (set as-was) (and ih-checks-pass (not daemon-bad)))
(outcome daemon-said (unchanged-containers) false)
(outcome docker-restart (yes no) false)       ; Docker started or restarted by the run
(outcome docker-said (is-down) false)
(outcome stack (brought-up) false)            ; the services' containers removed before, and up again after
(outcome docker-group (removed as-was) (and ih-checks-pass remove-group in-group))
(outcome ih-changes (none some) false)
(outcome ih-stops (yes no) false)
(outcome ih-status (zero one) false)
(outcome net-range (set as-was) (and ih (or (not root) user-root ih-manifests-pass)))   ; the range the broker takes the networks from

(outcome kvm-entry (set none as-was) (and ih-kvm (or (and kvm-range (not kvm-there)) (and (not kvm-range) kvm-earlier))))  ; the entry on /dev/kvm for the agent's user under Sysbox, with its udev rule
(outcome kvm-other (removed as-was) (and ih-kvm kvm-earlier))   ; an earlier run's entry for another ID
(outcome kvm-said (no-range) false)

; install.sh
(outcome is-stops (yes no) false)
(outcome is-status (zero one) false)
(outcome is-changes (none some) false)
(outcome test-tools (installed) false)
(outcome web (installed nothing) (and is (not root) is-no-stop))
(outcome web-earlier (launchers-as-were) false) ; what an earlier run installed of the driver
(outcome web-container (runs none) (and is (not root) is-no-stop)) ; the driver's container in the stack
(outcome flag-ignored (said) false)
(outcome listen (host loopback sign-in-alone) (and web-applies (not root) is-no-stop))
(outcome login (off on) (and web-applies (not root) is-no-stop))
(outcome flag-dropped (said) false)           ; a flag of the run before that this one lacks (INST-161)
(outcome launchers (linked none) installs-web)
(outcome user-units (none) (and is (not root) is-no-stop))      ; the sandbox's systemd user units after the run
(outcome env-file (written as-was) false)      ; the stack's environment file
(outcome cache-hint (named) false)

; --- install-host.sh -------------------------------------------------------------------------------------

(clause INST-10@a8f9464d5474 (and ih (or (not root) user-root))
  (packages as-was) (sysbox as-was) (daemon as-was) (docker-group as-was) (net-range as-was) (kvm-entry as-was) (kvm-other as-was) (ih-changes none))
(clause INST-10@a8f9464d5474 (and ih root user-root) (ih-stops yes) (ih-status one))
(clause INST-11@5528aad09b83 (and ih-reaches-packages tools-missing) (packages installed) (ih-changes some))
(clause INST-11@5528aad09b83 (and ih-checks-pass (not sysbox-ok) (not containers)) (sysbox installed) (ih-changes some))
(clause INST-12@bc425acfe32f (and ih-checks-pass pin (not sysbox-ok) (not containers))
  (sysbox installed) (sysbox-version pinned) (ih-changes some))
(clause INST-15@8cbb3f618026 (and ih containers) (docker-restart no))
(not-modelled INST-16@912467247af3 "a standalone fact (no home directory touched): no other requirement has install-host.sh write in one")
(clause INST-108@c2c02383c5fc (and ih-checks-pass (not sysbox-ok) containers) (sysbox as-was) (sysbox-said left-as-is))
(clause INST-153@954d200f8991 (and ih-checks-pass sysbox-half (not containers))
  (sysbox installed) (sysbox-runtime listed) (ih-changes some))
(clause INST-18@9643eb3a9498 ih-rerun
  (packages as-was) (sysbox as-was) (daemon as-was) (docker-group as-was) (kvm-entry as-was) (kvm-other as-was))
(clause INST-18@9643eb3a9498 (and ih-rerun (not ih-starts-docker))
  (docker-restart no) (ih-changes none))

(clause INST-144@74b13ef1cebe ih-checks-pass (net-range set))
(clause INST-145@4ab083d2138a (and ih-manifests-pass range-bad)
  (ih-stops yes) (ih-status one) (sysbox as-was) (daemon as-was) (docker-group as-was) (net-range as-was) (kvm-entry as-was) (kvm-other as-was))
(clause INST-146@44609fabf9d1 (and ih-manifests-pass engine-old)
  (ih-stops yes) (ih-status one) (sysbox as-was) (daemon as-was) (docker-group as-was) (net-range as-was) (kvm-entry as-was) (kvm-other as-was))

(clause INST-165@52b9ee27e0bb (and ih-kvm kvm-range (not kvm-there)) (kvm-entry set) (ih-changes some))
(not-modelled INST-166@9cb555fa31bd "what the entry outlasts once it is set (udev's events, a reboot), not what a run does")
(clause INST-167@e1b775df959a (and ih-kvm (not kvm-range)) (kvm-said no-range))
(clause INST-167@e1b775df959a (and ih-kvm (not kvm-range) kvm-earlier) (kvm-entry none) (kvm-other removed) (ih-changes some))

(not-modelled INST-13@f0bd273a705f "a standalone fact of the sandbox at large, not of an installer run")
(clause INST-14@dd1ad8fd8ac3 (and ih-checks-pass remove-group in-group) (docker-group removed) (ih-changes some))
(not-modelled INST-17@ff95e7c38d28 "how install-host.sh is run (what it needs), not what a run does")
(not-modelled INST-81@e1f4aa7743fd "a standalone fact (no driver code as root): drivers have no hook the model could run")
(clause INST-168@f9558286409e (and ih-kvm kvm-range kvm-earlier) (kvm-other removed) (ih-changes some))

; --- install.sh ------------------------------------------------------------------------------------------

(clause INST-19@ddbfb7f41ce6 (and is (not root) is-no-stop (not web-skipped)) (web installed) (web-container runs))
(not-modelled INST-20@61465dfb1c7e "a standalone fact (nothing machine-wide): no requirement of the model has install.sh install machine-wide")
(clause INST-21@934f99c9a3d1 (and is lacks-host-tool) (is-stops yes) (is-status one))
(clause INST-25@eeda4539720e rerun (is-changes none))
(clause INST-107@d57c7fa9c498 rerun (is-stops no) (is-status zero))
(clause INST-26@82e26b61cce7 (and is web-skipped) (web nothing) (launchers none) (web-container none))
(clause INST-53@e415584c65fb (and is skip-unknown) (is-stops yes) (is-changes none))
(clause INST-54@e5d0ee2724bc (and is web-skipped) (web-earlier launchers-as-were) (web-container none))
(clause INST-55@7bdc4a4940a2 (and is web-skipped web-flag) (flag-ignored said))
(clause INST-27@9006482dda40 (and is-checks-pass dev (not dev-present)) (test-tools installed) (is-changes some))
(clause INST-29@812b9f313d8b (and web-applies bind) (listen host))
(clause INST-29@812b9f313d8b (and web-applies bind (not prev-bind)) (is-changes some))
(clause INST-109@eff1a3990770 (and web-applies (not bind) (not sign-in)) (listen loopback))
(clause INST-109@eff1a3990770 (and web-applies (not bind) (not sign-in) (or prev-bind prev-sign-in)) (is-changes some))
(clause INST-30@cb43172a55c4 (and web-applies bind) (login off))
(clause INST-102@71a7211674e5 (and web-applies (not bind)) (login on))
(clause INST-157@70b794a39819 (and web-applies sign-in (not bind)) (listen sign-in-alone))
(clause INST-157@70b794a39819 (and web-applies sign-in (not bind) (not prev-sign-in)) (is-changes some))
(clause INST-161@4d9a68fdbfc8 (and web-applies (or (and prev-bind (not bind)) (and prev-sign-in (not sign-in)))) (flag-dropped said))
(clause INST-164@79143e064457 (and web-applies sign-in port-given) (flag-ignored said))

; --- Drivers ---------------------------------------------------------------------------------------------

(not-modelled INST-57@ff2790a7afe3 "what of a driver is installed, not whether: no other requirement installs more")
(not-modelled INST-58@c6c9c44e7155 "a directory with no manifest is no driver the model's situations hold")
(clause INST-59@ef217bfd0b94 (and is manifest-bad) (is-stops yes) (is-changes none))
(clause INST-59@ef217bfd0b94 (and ih manifest-bad (not no-python3))
  (packages as-was) (sysbox as-was) (daemon as-was) (docker-group as-was) (kvm-entry as-was) (kvm-other as-was) (ih-changes none))
(clause INST-59@ef217bfd0b94 (and ih root (not user-root) manifest-bad no-python3)
  (packages installed) (sysbox as-was) (daemon as-was) (docker-group as-was) (kvm-entry as-was) (kvm-other as-was))
(clause INST-60@c1243df81169 (and is dup-declared) (is-stops yes) (is-changes none))
(clause INST-61@b98d988176b2 (and is bad-arg) (is-stops yes) (is-status one) (is-changes none))
(not-modelled INST-62@7c78de011756 "what --help prints, not what it changes (INST-103 is)")
(clause INST-103@f43853cc3c47 (and is help) (is-changes none))
(clause INST-63@57233c929a28 (and installs-web (not no-launchers)) (launchers linked))
(clause INST-63@57233c929a28 (and installs-web (not no-launchers) (not launchers-linked)) (is-changes some))
(clause INST-64@6d1d28869a2d (and is no-launchers) (launchers none))
(not-modelled INST-65@b2502d073c11 "the order of a run's steps, not their outcome")
(not-modelled INST-66@ededcdfd11b3 "what a hook is handed, not whether it runs")
(clause INST-67@4acd7dd3e34f (and is hook-fails) (is-stops yes) (is-status one))
(not-modelled INST-76@9a46ea12ca3b "a fact of the manifest of run.sh's driver, not of an installer run")

; --- Drivers › Systemd units -----------------------------------------------------------------------------

(clause INST-158@69feb1b75607 (and is (not root) is-no-stop) (user-units none))

; --- The host services' environment ----------------------------------------------------------------------

(clause INST-88@acddf087cf01 (and is-checks-pass (not env-newline)) (env-file written))
(clause INST-88@acddf087cf01 (and is-checks-pass (not env-newline) (not env-current)) (is-changes some))
(clause INST-140@9261888e766f (and is-checks-pass env-newline) (env-file as-was) (is-stops yes) (is-status one))
(not-modelled INST-89@ac2d4cb92134 "what the file holds, not whether it is written")
(not-modelled INST-90@6cbecc0443b3 "a service's start, not an installer run")
(not-modelled INST-91@06475976230a "a service's start, not an installer run")
(not-modelled INST-92@2148bd3aedc2 "run.sh's start, not an installer run")
(not-modelled INST-93@3a2a77888173 "the file's mode, not whether it is written")
(not-modelled INST-94@8285cbc8cd3a "a service's start, not an installer run")
(not-modelled INST-95@b727bf2f7ae3 "how the services read the file, not an installer run")

; --- Docker's build cache --------------------------------------------------------------------------------

(clause INST-39@a0e3bc06f835 (and ih-checks-pass (= cache low) (not containers)) (daemon set) (ih-changes some))
(not-modelled INST-40@c16ef6750fb1 "what the changed file keeps, not whether it changes")
(not-modelled INST-48@76128540518e "where the old file is saved, not whether the file changes")
(clause INST-49@a9151ebef752 (and ih-checks-pass (= cache low) (not containers)) (docker-restart yes))
(clause INST-149@b4f1ecdb54aa (and ih-checks-pass (= cache low) (not containers) start-fails) (daemon set) (docker-said is-down))
(clause INST-150@2f2ed2e24375 ih-starts-docker (docker-restart yes) (ih-changes some))
(clause INST-150@2f2ed2e24375 (and ih-checks-pass (= docker d-stopped) (or (= cache enough) (= cache gc-off))) (docker-restart no))
(clause INST-151@65a29b1801dd (and ih-checks-pass services-run (not containers) (not start-fails) (or (= cache low) (not sysbox-ok))) (stack brought-up))
(clause INST-154@565c101b1d54 (and ih-checks-pass services-gone (or (= docker d-runs) ih-starts-docker) (not start-fails)) (stack brought-up) (ih-changes some))
(clause INST-154@565c101b1d54 (and ih-checks-pass cut-short systemd) (broker of-this-run))
(clause INST-104@498d0dfb063a (and ih daemon-bad) (daemon as-was))
(clause INST-41@2c0507c6f0bf (and ih-checks-pass (= cache low) containers) (daemon as-was) (daemon-said unchanged-containers))
(clause INST-42@82e99c9dc4c3 (and ih (or (= cache enough) (= cache gc-off))) (daemon as-was))
(clause INST-43@a79e3fa85678 (and is (= cache low)) (cache-hint named))
