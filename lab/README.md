# Lab

The PoC engineer's experiments, one directory each (`<NNN>-<slug>/`: README.md, run.sh, results/).
Up to 039 each experiment's number is the ID of the assumption it tests, ASM-nn of
[research/assumptions.md](../research/assumptions.md): 001–024 from the docker-stack research
([research/docker-stack/](../research/docker-stack/index.md)), 025–038 from the compose-stack research
([research/compose-stack/](../research/compose-stack/index.md); **[NET]** marks the assumptions its
"networks only" verdict rests on), 039 from the session-cards research
([research/session-cards/](../research/session-cards/index.md)). From 040 on a number is no longer an assumption's: 040–049, 065–072, 075 and 076 are from the compose-update research
([research/compose-update/](../research/compose-update/index.md)) and ran on 2026-12-30 with the real stack's images on stand-in hosts, 042 also in a virtual machine, 071 and 072 on stand-ins of GitHub; what they share is in
[level2/](level2/README.md). 050–055 test OpenShell (see [openshell-vm](openshell-vm/README.md), below). 056–064, 073 and 074 are from the kvm-broker research, below. Of the compose-update research's assumptions ASM-96, CI making a release at GitHub, stays `untested`: it needs a repository whose packages and releases may be written to, and a push to its default branch. 001–039 all ran on 2026-12-20 in a nested sandbox (Docker 29.10.2 in a user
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
| [040-stack-from-compose](040-stack-from-compose/README.md) | ASM-54 | the real stack runs from a published compose file and files on disk, without `stack.py up` | confirmed | 2026-12-30 |
| [041-mounts-led-elsewhere](041-mounts-led-elsewhere/README.md) | ASM-65 | no container can lead another's mount elsewhere once the home copies have moved | confirmed | 2026-12-30 |
| [042-boot-without-unit](042-boot-without-unit/README.md) | ASM-55 | the stack comes up after a real boot and after Docker's restart without a unit of ours | confirmed | 2026-12-30 |
| [043-no-other-unit](043-no-other-unit/README.md) | the user's requirement | no systemd unit of ours but the Docker broker's two, on a new machine and on a migrated one | confirmed | 2026-12-30 |
| [044-update-keeps-session](044-update-keeps-session/README.md) | ASM-58 | an update leaves a running session alone and changes only what differs | confirmed | 2026-12-30 |
| [045-publish-and-fetch](045-publish-and-fetch/README.md) | ASM-57 | CI publishes the compose file, root fetches it without a login | inconclusive (publishing to ghcr.io from CI is untested; the rest holds) | 2026-12-30 |
| [046-late-address](046-late-address/README.md) | ASM-56 | the broker starts the web server once its address is there | confirmed (but an update without the address takes the stack down) | 2026-12-30 |
| [047-docker-restart-sysbox](047-docker-restart-sysbox/README.md) | ASM-59 | Sysbox installs in between, and the stack comes back from a snapshot | confirmed | 2026-12-30 |
| [048-network-gone](048-network-gone/README.md) | ASM-60 | a run that ends while a container is stopped leaves none that `up` cannot start | confirmed | 2026-12-30 |
| [049-wait-one-shot](049-wait-one-shot/README.md) | docker/compose#14523 | `up --wait` beside a one-shot container needs Compose 5.8.1, not 5.7.1 | refuted (5.7.1 is enough) | 2026-12-30 |
| [050-open-internet-proxy](050-open-internet-proxy/README.md) | ASM-79 | OpenShell: open internet by a proxy of ours as one `tcp` host (needs `tls: skip`), GitHub and a model host by its own rules and placeholders | inconclusive (all but `gh api user` and a private clone, which need a user's token) | 2026-12-30 |
| [051-docker-beside-sandbox](051-docker-beside-sandbox/README.md) | ASM-73 | OpenShell: Docker's client in the sandbox against `dockerd` in a Sysbox container: attach, exec, build, port, bind mount | confirmed | 2026-12-30 |
| [052-gateway-restarts](052-gateway-restarts/README.md) | ASM-72 | OpenShell: sandboxes back with their files after a planned restart, and after a kill by stop and start | confirmed | 2026-12-30 |
| [053a-claude-through-our-proxy](053a-claude-through-our-proxy/README.md) | ASM-75 | OpenShell: Claude Code on a subscription through our credential proxy | inconclusive (all but the real login works) | 2026-12-30 |
| [053b-claude-by-placeholder](053b-claude-by-placeholder/README.md) | ASM-47 | OpenShell: Claude Code with a placeholder as its subscription token | inconclusive (all but the real token works) | 2026-12-30 |
| [054-vpn-by-policy](054-vpn-by-policy/README.md) | ASM-82 | OpenShell: one VPN for the gateway, who may use it by policy (names need a supervisor image of ours) | confirmed | 2026-12-30 |
| [055-gateway-without-socket](055-gateway-without-socket/README.md) | ASM-71 | OpenShell: the gateway without Docker's socket, the stock driver in a container of its own | confirmed | 2026-12-30 |
| [056-device-by-group](056-device-by-group/README.md) | ASM-85 | a registered container opens `/dev/kvm` by the device's group and boots a guest ten times in a row: 50 of 50 with KVM on a real CPU (nested); one of 20 hung on the emulated host | confirmed | 2026-12-31 |
| [057-broker-starts-vm](057-broker-starts-vm/README.md) | ASM-86 | the plugin's process registers the VM's container; it is gone within 10 s of the session's end (emulated host, and KVM on a real CPU) | confirmed | 2026-12-31 |
| [058-reached-network](058-reached-network/README.md) | ASM-87 | one isolated network carries a 10-minute SSH session from the process to the VM, and nobody else connects (emulated host, and KVM on a real CPU) | confirmed | 2026-12-31 |
| [059-streamed-image](059-streamed-image/README.md) | ASM-89 | an image streamed through the process arrives unchanged at 230 MB/s or more and boots; by its own boot loader its login came after 131 to 209 s, one layer deeper than on a host, whose 120 s are still to be measured | inconclusive | 2026-12-31 |
| [060-hostile-images](060-hostile-images/README.md) | ASM-90 | the checks before QEMU refuse or bound hostile images and pass Debian's, Ubuntu's and Fedora's | confirmed | 2026-12-30 |
| [061-default-image-overlay](061-default-image-overlay/README.md) | ASM-93 | two VMs boot from overlays over one file in the image's layer, which stays as it was: logins after 43 and 45 s, the kernel started directly (158 s by GRUB, one layer deeper than on a host) | confirmed | 2026-12-31 |
| [062-claims-limit](062-claims-limit/README.md) | ASM-88 | claims put, listed and withdrawn never let more than the limit run (1000 VMs, 10 brokers) | confirmed | 2026-12-30 |
| [063-qemu-address-limit](063-qemu-address-limit/README.md) | ASM-91 | QEMU works under `RLIMIT_AS` of the guest plus 2 GiB: it ends in some starts and under load, on a real CPU too | refuted | 2026-12-31 |
| [064-nested-kvm](064-nested-kvm/README.md) | ASM-92 | a user of the guest has KVM in there: only the user's host can say; no longer needed, as the user decided against nested KVM | inconclusive | 2026-12-30 |
| [065-bugfix-update](065-bugfix-update/README.md) | ASM-100 | a bugfix arrives by the plain `docker compose up -d` under the moved tag `X.Y`, a run going on | confirmed | 2026-12-30 |
| [066-minor-update](066-minor-update/README.md) | ASM-94 | a minor arrives by the new archive's `install-host.sh` alone, all containers anew, a run going on | confirmed | 2026-12-30 |
| [067-no-older-image](067-no-older-image/README.md) | ASM-95 | no older image comes back by `install.sh`, an older folder's too, or by a new run | confirmed (an older folder's `install.sh` gives wrong advice where the template's version differs) | 2026-12-30 |
| [068-migration-order](068-migration-order/README.md) | the task's, on ASM-65 | the migration's order around an `install-host.sh` that starts the stack, a run open | confirmed | 2026-12-30 |
| [069-install-from-clone](069-install-from-clone/README.md) | ASM-97 | a clone's file has the bare names, its update works, and no registry is asked | confirmed | 2026-12-30 |
| [070-bugfix-on-older-host](070-bugfix-on-older-host/README.md) | ASM-102 | the real images of a later push run on the older host's part | confirmed (one pair of commits) | 2026-12-30 |
| [071-version-program](071-version-program/README.md) | ASM-101 | CI's program gives the right versions, also after a cut at each step | confirmed (GitHub a stand-in) | 2026-12-30 |
| [072-weekly-older-inputs](072-weekly-older-inputs/README.md) | ASM-98 | with one condition more the weekly build leaves no image of older inputs | confirmed (docker and gh stand-ins) | 2026-12-30 |
| [073-qemu-limit-one-arena](073-qemu-limit-one-arena/README.md) | ASM-103 | with `MALLOC_ARENA_MAX=1`, QEMU starts ten times and runs 10 minutes under load within `RLIMIT_AS` of the guest plus 2 GiB (KVM on a real CPU, nested) | confirmed | 2026-12-31 |
| [074-no-nested-kvm](074-no-nested-kvm/README.md) | – | a guest with `-cpu host,vmx=off` has no usable `/dev/kvm` (Intel; `svm=off` on AMD not tried) | confirmed | 2026-12-31 |
| [075-main-tag](075-main-tag/README.md) | ASM-81 | with the images under the moving tag `main`, `up -d --pull always` changes only what differs, and nothing where the registry is away | confirmed (`install.sh` needs three small changes; new images on an older compose file fail without a word from the command) | 2026-12-30 |
| [076-web-server-last](076-web-server-last/README.md) | ASM-80 | started last, the web server's container alone is down without its address, and the command brings it | confirmed | 2026-12-30 |
| [077-gateway-egress](077-gateway-egress/README.md) | ASM-117 | agentgateway: TLS opened for GitHub alone, tokens from files, push and pull request by rule, npm | inconclusive (all but a prompt answered by Claude's real API) | 2027-01-01 |
| [078-gateway-who-calls](078-gateway-who-calls/README.md) | the user's concept | agentgateway tells sessions apart by address, with a network for each and nothing minted | confirmed | 2027-01-01 |
| [079-gateway-no-way-round](079-gateway-no-way-round/README.md) | the user's concept | sessions reach nothing but the gateway, and nothing with it stopped | confirmed (with three settings that are not the default) | 2027-01-01 |
| [080-gateway-path-per-session](080-gateway-path-per-session/README.md) | the user's concept | one shared service, each session its own path, whatever the spelling (ASM-111's test with agentgateway) | confirmed (with `normalize`) | 2027-01-01 |
| [081-gateway-rules-change](081-gateway-rules-change/README.md) | the user's concept | rules change by file in under a second, the others' connections go on | confirmed (what is open under a rule taken away goes on too) | 2027-01-01 |
| [082-gateway-tcp](082-gateway-tcp/README.md) | the user's concept | `ssh` and `psql` into two VPNs with the same address, by name and by session | confirmed (VPNs are stand-ins) | 2027-01-01 |
| [083-gateway-mcp-by-role](083-gateway-mcp-by-role/README.md) | the user's concept | MCP tools by caller and by argument, a list of roles for each lead, Claude Code unchanged | confirmed (no counting: `maxSessions` stays ours) | 2027-01-01 |
| [084-gateway-inwards](084-gateway-inwards/README.md) | the user's concept | browser to each session's server and WebSocket at a name of its own, not from one session to another | confirmed (three browsers; a link may open the other) | 2027-01-01 |
| [085-gateway-restart](085-gateway-restart/README.md) | the user's concept | sessions outlive the gateway's restart; a second one takes over without a failed request | confirmed (no cut connection only with a minimum deadline) | 2027-01-01 |
| [086-gateway-claude-login](086-gateway-claude-login/README.md) | the user's concept | Claude Code with a placeholder, its token added by agentgateway | inconclusive (all but the real token works) | 2027-01-01 |
| [087-service-without-security](087-service-without-security/README.md) | the user's design | a service that checks nothing, behind agentgateway: it names the caller and decides each op; a new run adds data, no rule | confirmed (the caller is the container) | 2027-01-02 |
| [088-own-wire-through](088-own-wire-through/README.md) | the user's design | our own wire through agentgateway as TCP: it decides on connections alone, and can name the caller only by a port | confirmed (for comparison) | 2027-01-02 |
| [089-into-a-session](089-into-a-session/README.md) | the user's design | executor and broker into their own run's containers alone, HTTP and `ssh`; a misled broker is refused | confirmed (a broker of one run) | 2027-01-02 |
| [090-many-networks](090-many-networks/README.md) | the user's design | one gateway on 62 networks, up to 150, sessions coming and going beside it | confirmed | 2027-01-02 |
| [091-all-depends-on-it](091-all-depends-on-it/README.md) | the user's design | nothing passes with the gateway stopped; a second one takes over without a failed call | confirmed (a crash of a single one: about 9 s) | 2027-01-02 |
| [092-credential-routes](092-credential-routes/README.md) | the user's design | the credential proxy's routes as agentgateway's rules, for two runs | confirmed (not `accessBoundary`; a login's token stays ours) | 2027-01-02 |
| [093-from-the-host](093-from-the-host/README.md) | the user's design | from the host to a service without our key, another local user refused: three ways | confirmed (which one is the user's to decide) | 2027-01-02 |
| [094-web-edge](094-web-edge/README.md) | the user's design | web server and web driver apart; browser to demo and editor by the gateway, no driver on a session's network | confirmed | 2027-01-02 |
| [095-real-host](095-real-host/README.md) | ASM-130 | no way round the gateway, and nothing for another local user, on a real host (a VM) | confirmed (the host's public addresses must be blocked too) | 2027-01-02 |

[openshell-vm](openshell-vm/README.md) is no experiment but the virtual machine that 050 to 055 ran in: OpenShell does not run inside a Sysbox container. From 050 on the number is no longer the assumption's.

077 to 086 ask whether agentgateway can be the one policy point; what they share, with the settings it needs, is in [agentgateway](agentgateway/README.md), no experiment either.

087 to 095 ask whether it can carry **all** security mechanisms, so that the containers hold application code alone: the answer, what of ours would go and [the decisions that are the user's](agentgateway/README.md#decisions) are on [the same page](agentgateway/README.md#087-to-095).
