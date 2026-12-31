# Lab

The PoC engineer's experiments, one directory each (`<NNN>-<slug>/`: README.md, run.sh, results/).
Up to 039 each experiment's number is the ID of the assumption it tests, ASM-nn of
[research/assumptions.md](../research/assumptions.md): 001–024 from the docker-stack research
([research/docker-stack/](../research/docker-stack/index.md)), 025–038 from the compose-stack research
([research/compose-stack/](../research/compose-stack/index.md); **[NET]** marks the assumptions its
"networks only" verdict rests on), 039 from the session-cards research
([research/session-cards/](../research/session-cards/index.md)). All ran on 2026-12-20 in a nested sandbox (Docker 29.10.2 in a user
namespace, kernel 6.8.0), not on a real host; 025–038 mostly inside privileged "stand-in host"
containers running their own Docker Engine 28.0.4 or 29.10.2 (iptables and nftables backends); 039 in a
Playwright container with headless Chromium, Firefox and WebKit builds. Each
README says what that limits, and where a verdict needs a real host, the commands to decide it there.

056 to 064 are from the kvm-broker research ([research/kvm-broker/](../research/kvm-broker/index.md)), ASM-85 to ASM-93, and 073 and 074 follow them. On 2026-12-30: 060, 062 and the speed half of 059 in the sandbox itself, the others on an **emulated host** with a `/dev/kvm` of
its own, since the sandbox could not open the machine's (#588). On 2026-12-31, all of the others but 064 again in a **VM with KVM on a real CPU**, with nesting: no bare host. [kvm-host](kvm-host/README.md) says what that shows and what not, and has **the one command for a host with KVM** (`kvm-host/on-kvm.sh`).

| Experiment | Tests | Assumption (short) | Verdict | Date |
|---|---|---|---|---|
| [001-peercred](001-peercred/README.md) | ASM-01 | SO_PEERCRED reports a `--user uid:gid` container as that uid and gid | confirmed | 2026-12-20 |
| [002-broker-uid](002-broker-uid/README.md) | ASM-02 | the real broker serves a uid:gid container and closes a root one | confirmed | 2026-12-20 |
| [003-passwd-entry](003-passwd-entry/README.md) | ASM-03 | an `/etc/passwd` entry for the uid makes `pwd.getpwuid` work (build-time entry recommended) | confirmed | 2026-12-20 |
| [004-broker-same-path](004-broker-same-path/README.md) | ASM-04 | the broker accepts same-path sources made in the container, refuses container-only or renamed paths | confirmed | 2026-12-20 |
| [005-socket-into-agent](005-socket-into-agent/README.md) | ASM-05 | a socket served in the host-side container is reachable from an agent container | confirmed | 2026-12-20 |
| [006-scm-rights](006-scm-rights/README.md) | ASM-06 | a listening socket passed with SCM_RIGHTS across containers accepts connections | confirmed | 2026-12-20 |
| [007-pid-json](007-pid-json/README.md) | ASM-07 | a pid as a JSON number crosses only a shared PID namespace | confirmed | 2026-12-20 |
| [008-session-mount-sources](008-session-mount-sources/README.md) | ASM-08 | `$HOME`, `/tmp`, `/run/claude-sandbox` at same paths cover every mount source of a session | inconclusive | 2026-12-20 |
| [009-loopback-reach](009-loopback-reach/README.md) | ASM-09 | host networking reaches `127.0.0.1`-published ports, a bridge does not | confirmed | 2026-12-20 |
| [010-loopback-listen](010-loopback-listen/README.md) | ASM-10 | a host-networked server on `127.0.0.1` is reached from the host, not from a bridge | confirmed | 2026-12-20 |
| [011-hostname](011-hostname/README.md) | ASM-11 | host networking keeps the host's `gethostname()` (gcp-vm `host_id`) | confirmed | 2026-12-20 |
| [012-jobs-no-systemd](012-jobs-no-systemd/README.md) | ASM-12 | the job runner works without systemd (no scopes, answers, timeout kill) | confirmed | 2026-12-20 |
| [013-holder-survives-restart](013-holder-survives-restart/README.md) | ASM-13 | holder and run job survive a supervisor restart of the real sandbox daemon, which takes the run back | confirmed | 2026-12-20 |
| [014-userns-remap-unit](014-userns-remap-unit/README.md) | ASM-14 | on a userns-remap daemon, the fixed flags with `--userns host` reach the broker as the uid | confirmed | 2026-12-20 |
| [015-image-build-host](015-image-build-host/README.md) | ASM-15 | the user builds `claude-sandbox-host:NAME` through the broker's `image.build` | confirmed | 2026-12-20 |
| [016-setuid-capdrop](016-setuid-capdrop/README.md) | ASM-16 | a user-built image under `--user`, `--cap-drop ALL`, `no-new-privileges` gains nothing | confirmed | 2026-12-20 |
| [017-reboot-no-login](017-reboot-no-login/README.md) | ASM-17 | root's unit starts the host-side container after a reboot with no login and no lingering | confirmed | 2026-12-20 |
| [018-update-via-supervisor](018-update-via-supervisor/README.md) | ASM-18 | the web UI's update restarts every program, itself last, via the supervisor; sessions survive | confirmed | 2026-12-20 |
| [019-update-in-container](019-update-in-container/README.md) | ASM-19 | `git pull --ff-only`, the uv sync and the web build work in the container as the uid | confirmed | 2026-12-20 |
| [020-thin-cli](020-thin-cli/README.md) | ASM-20 | `drivers/cli` attaches with the host's system `python3` alone to a daemon in the container | confirmed | 2026-12-20 |
| [021-host-image](021-host-image/README.md) | ASM-21 | one image holds every host program, each starting as the uid with no capabilities | confirmed | 2026-12-20 |
| [022-container-venv](022-container-venv/README.md) | ASM-22 | a container-only `UV_PROJECT_ENVIRONMENT` keeps the shared checkout usable; a shared `.venv` does not | confirmed | 2026-12-20 |
| [023-systemd-pid1](023-systemd-pid1/README.md) | ASM-23 | systemd as PID 1 fails unprivileged and needs root, CAP_SYS_ADMIN and a writable cgroup | refuted | 2026-12-20 |
| [024-same-path-marker](024-same-path-marker/README.md) | ASM-24 | a marker's device and inode tell a same-path mount from a missing or different one | confirmed | 2026-12-20 |
| [025-isolated-host-out](025-isolated-host-out/README.md) | ASM-25 [NET] | an isolated internal network keeps host processes of another uid out; a plain `--internal` one does not (stand-ins; real host to run) | inconclusive | 2026-12-20 |
| [026-cross-network-netadmin](026-cross-network-netadmin/README.md) | ASM-26 [NET] | a container only on X, even with `NET_ADMIN` routes or a claimed address, reaches no container only on Y (both backends) | confirmed | 2026-12-20 |
| [027-ingress-names-network](027-ingress-names-network/README.md) | ASM-27 [NET] | per-interface `SO_BINDTODEVICE` listeners (unprivileged) name the caller's network; the local address does not | confirmed | 2026-12-20 |
| [028-spoofed-source](028-spoofed-source/README.md) | ASM-28 [NET] | a `NET_ADMIN` client with a spoofed source in Y's subnet completes no connection to a service on X and Y | refuted | 2026-12-20 |
| [029-icc-off-egress](029-icc-off-egress/README.md) | ASM-29 [NET] | `enable_icc=false` keeps an egress network's members apart, with internet (needs `br_netfilter`) | inconclusive | 2026-12-20 |
| [030-api-version-isolated](030-api-version-isolated/README.md) | ASM-30 [NET] | the broker's `/v1.41` creates isolated networks as `/v1.48` does | confirmed | 2026-12-20 |
| [031-network-scale](031-network-scale/README.md) | ASM-31 | 300 `/28` isolated networks, one container on 150, every op under 0.5 s | confirmed | 2026-12-20 |
| [032-run-outlives-recreate](032-run-outlives-recreate/README.md) | ASM-32 | a run container outlives compose re-creating the sandbox service, which reconnects and takes it back | confirmed | 2026-12-20 |
| [033-liveness-by-container-id](033-liveness-by-container-id/README.md) | ASM-33 | a service notices a run container's end by its id within 10 s, and takes back only live runs | confirmed | 2026-12-20 |
| [034-job-executor-container](034-job-executor-container/README.md) | ASM-34 | a job executor in a job container keeps timeouts (every process), 64 MiB and latency | refuted | 2026-12-20 |
| [035-root-unit-compose](035-root-unit-compose/README.md) | ASM-35 | root's unit runs compose at boot with no login; re-creating one service leaves run containers and networks | confirmed | 2026-12-20 |
| [036-web-relay-run-network](036-web-relay-run-network/README.md) | ASM-36 | the web server relays HTTP and WebSocket over a run network; the agent reaches none of its listeners | confirmed | 2026-12-20 |
| [037-ipv6-default-on](037-ipv6-default-on/README.md) | ASM-37 [NET] | with IPv6 on by daemon default, `EnableIPv6=false` or both modes isolated leave no way in (stand-ins; real host to run) | inconclusive | 2026-12-20 |
| [038-egress-host-rule](038-egress-host-rule/README.md) | ASM-38 [NET] | root's nftables output rule keeps host processes off egress containers, which keep their internet (stand-ins; real host to run) | inconclusive | 2026-12-20 |
| [039-popover-hint](039-popover-hint/README.md) | ASM-39 | `popover=hint` + `interestfor` opens a card on hover and focus without JS in Chromium, Firefox, WebKit | refuted (Chromium only; JS fallback works in all three) | 2026-12-20 |
| [056-device-by-group](056-device-by-group/README.md) | ASM-85 | a registered container opens `/dev/kvm` by the device's group and boots a guest ten times in a row: 50 of 50 with KVM on a real CPU (nested); one of 20 hung on the emulated host | confirmed | 2026-12-31 |
| [057-broker-starts-vm](057-broker-starts-vm/README.md) | ASM-86 | the plugin's process registers the VM's container; it is gone within 10 s of the session's end (emulated host, and KVM on a real CPU) | confirmed | 2026-12-31 |
| [058-reached-network](058-reached-network/README.md) | ASM-87 | one isolated network carries a 10-minute SSH session from the process to the VM, and nobody else connects (emulated host, and KVM on a real CPU) | confirmed | 2026-12-31 |
| [059-streamed-image](059-streamed-image/README.md) | ASM-89 | an image streamed through the process arrives unchanged at 230 MB/s or more and boots; by its own boot loader its login came after 131 to 209 s, one layer deeper than on a host, whose 120 s are still to be measured | inconclusive | 2026-12-31 |
| [060-hostile-images](060-hostile-images/README.md) | ASM-90 | the checks before QEMU refuse or bound hostile images and pass Debian's, Ubuntu's and Fedora's | confirmed | 2026-12-30 |
| [061-default-image-overlay](061-default-image-overlay/README.md) | ASM-93 | two VMs boot from overlays over one file in the image's layer, which stays as it was: logins after 43 and 45 s, the kernel started directly (158 s by GRUB, one layer deeper than on a host) | confirmed | 2026-12-31 |
| [062-claims-limit](062-claims-limit/README.md) | ASM-88 | claims put, listed and withdrawn never let more than the limit run (1000 VMs, 10 brokers) | confirmed | 2026-12-30 |
| [063-qemu-address-limit](063-qemu-address-limit/README.md) | ASM-91 | QEMU works under `RLIMIT_AS` of the guest plus 2 GiB: it ends in some starts and under load, on a real CPU too | refuted | 2026-12-31 |
| [064-nested-kvm](064-nested-kvm/README.md) | ASM-92 | a user of the guest has KVM in there: only the user's host can say; no longer needed, as the user decided against nested KVM | inconclusive | 2026-12-30 |
| [073-qemu-limit-one-arena](073-qemu-limit-one-arena/README.md) | ASM-103 | with `MALLOC_ARENA_MAX=1`, QEMU starts ten times and runs 10 minutes under load within `RLIMIT_AS` of the guest plus 2 GiB (KVM on a real CPU, nested) | confirmed | 2026-12-31 |
| [074-no-nested-kvm](074-no-nested-kvm/README.md) | – | a guest with `-cpu host,vmx=off` has no usable `/dev/kvm` (Intel; `svm=off` on AMD not tried) | confirmed | 2026-12-31 |
