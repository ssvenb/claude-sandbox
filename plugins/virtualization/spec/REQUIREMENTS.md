# Requirements of `plugins/virtualization`

What `plugins/virtualization` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### virtualization

- **VIRT-01** The virtualization plugin shall run when one of its switches is set, as a project's need: whatever role a session takes, it has them.
- **VIRT-02** Where `docker` is on (default off), the virtualization plugin shall install Docker Engine, CLI, compose and buildx with a daemon of the sandbox's own, running the sandbox under the host's Sysbox runtime (`sysbox-runc`), never the host's socket, so the agent sees neither the host's containers nor another sandbox's.
- **VIRT-03** If `docker` is on and the host's Docker does not list the Sysbox runtime (`sysbox-runc`) or does not answer, then the virtualization plugin shall stop the run with an error message saying that Docker needs the Sysbox runtime.
- **VIRT-08** If `docker` is on and the sandbox's own Docker daemon exits, or does not answer within 30 s of its start, then the virtualization plugin shall warn, naming `/var/log/dockerd.log`, and go on with the boot.
- **VIRT-10** Where `docker` is on, a container that the sandbox's own Docker daemon starts shall resolve each name that the sandbox itself resolves, although the sandbox's own resolver is a loopback address on its network.
- **VIRT-11** If `docker` is on and the resolver that the virtualization plugin starts in the sandbox for VIRT-10 does not start, then the virtualization plugin shall warn once, saying that the containers of the sandbox's own Docker may not resolve the names the sandbox resolves, and go on with the boot, VIRT-10 aside, with the sandbox's own Docker daemon started all the same (VIRT-02); where that resolver starts, it shall give no such warning.
- **VIRT-05** Where `kvm` is on (default off), the virtualization plugin shall hand the agent's container no device of the host, `/dev/kvm` among them, and give the agent the `kvm` command (VIRT-19) and `ssh kvm` (VIRT-31) in its place.
- **VIRT-07** Where `kvm` is on, the virtualization plugin shall ship QEMU in the image of the VM's container (VIRT-17) and, of what belongs to it, `qemu-img` alone in the agent's image, beside an `ssh` client.
- **VIRT-06** If `kvm` is on and the runtime port answers that the host has no character device `/dev/kvm` (the feature `kvm`, RTM-05), then the virtualization plugin shall stop the run with an error message naming `/dev/kvm`.
- **VIRT-09** Where `kvm` is on, the virtualization plugin shall brief the agent that `kvm up` starts its one VM and `ssh kvm` (`scp`, `rsync -e ssh`) reaches it, which CPUs, memory and disk it has, how it boots an image of the agent's and what that image must have (VIRT-36), that there is no `/dev/kvm` in the sandbox and none in the VM, that the VM and its disk are gone with `kvm down`, with the session's end and after `idleMinutes` with no `ssh kvm` connection and none of the agent's processes in it, which a detached process (`nohup`, `tmux`) prevents, and that the host's VMs are limited (VIRT-25).

#### The KVM broker

Where `kvm` is on, a broker beside the sandbox starts the run's VM in a container of its own, the *VM's container*, which alone has the host's `/dev/kvm`.
What was measured for it ran in a VM with nested KVM on one Intel CPU, not on a bare host ([lab](../../../lab/kvm-host/README.md)).

- **VIRT-12** When a run with `kvm` on starts that none of VIRT-03, VIRT-06, VIRT-13, VIRT-14 and VIRT-18 has stopped, the virtualization plugin shall start one KVM broker for the run, in a container of its own outside the agent's (SBX-38, SBX-39), which starts each VM of the run in the VM's container (SBX-13). (PoC: lab/057-broker-starts-vm)
- **VIRT-13** If `kvm` is on and a container that is started as the VM's container is (SEC-149) cannot open `/dev/kvm`, then the virtualization plugin shall stop the run with an error message naming `/dev/kvm`, its group's ID and the system's reason. (PoC: lab/056-device-by-group)
- **VIRT-14** If `kvm` is on and the container of VIRT-13 forwards packets (its `net.ipv4.ip_forward` is not 0: root's Docker broker is of a version before SEC-148), then the virtualization plugin shall stop the run with an error message naming `sudo ./install-host.sh`.
- **VIRT-15** If the KVM broker exits during its start, or does not answer on its port 30 s after it started, then the virtualization plugin shall stop the run with an error message holding the last 20 lines of the broker's output.
- **VIRT-16** The virtualization plugin shall take from this machine's settings (`settings.json`) `hostVms`, the VMs at once on the host (default 2), `cpus`, the CPUs of each VM (default 2), `memoryGb`, the GiB of memory of each VM (default 4), and `idleMinutes`, the minutes after which a VM that nobody uses is ended (default 5; 0: never, VIRT-42), and from the project's settings `image` with `imageSha256`, the URL and the SHA-256 of the image that `kvm up` boots (default: a Debian 13 cloud image that the plugin pins), `diskGb`, the GiB of each VM's disk (default 20), and `imageGb`, the largest image in GiB that `kvm up --image` takes (default 10), each as it stood when the run started.

```json
{"plugins": {"virtualization": {"hostVms": 2, "cpus": 2, "memoryGb": 4, "idleMinutes": 5}}}
```

- **VIRT-17** When a run with `kvm` on starts and the image `claude-sandbox-kvm` of the VM's container, which holds QEMU and the project's image (VIRT-16), is not there as the plugin's version and these settings ask for it, the virtualization plugin shall build it before the agent's container starts.
- **VIRT-18** If the image of VIRT-17 cannot be built (the project's image cannot be fetched, has another SHA-256 than `imageSha256` or none is set for it, or is one that SEC-153 refuses, say), then the virtualization plugin shall stop the run with an error message naming the cause.

#### The `kvm` command

- **VIRT-19** Where `kvm` is on, the virtualization plugin shall put a `kvm` command on the agent's PATH, which asks the KVM broker, with `kvm up [--image URL|FILE [--sha256 HEX]]`, `kvm down` and `kvm status`.
- **VIRT-20** When the agent runs `kvm up` while the run has no VM, the KVM broker shall start the run's VM from the project's image, with the CPUs, memory and disk of VIRT-16 and nothing of an earlier VM's disk, and, once it takes the broker's SSH login, have `kvm up` exit 0 with the VM's description.
- **VIRT-21** When the agent runs `kvm up --image URL|FILE` while the run has no VM, the `kvm` command shall fetch the URL itself, in the agent's container, or read the file there, and stream it through the KVM broker to the VM's container, from which the VM is started as VIRT-20 says once the image has passed SEC-152 and SEC-153, and print the SHA-256 of the bytes that arrived.
- **VIRT-22** If a VM takes no SSH login of the KVM broker's within its time (120 s after its container started for the plugin's own Debian 13 image; 300 s for any other, counted from that image's last byte where `kvm up` streamed it, else from the container's start), then the KVM broker shall end the VM and have `kvm up` exit 1 with an error message saying so and holding the last 20 lines of the VM's serial console.
- **VIRT-23** While `kvm up` streams an image or waits for the VM's login, it shall print at least every 30 s one line saying which of the two it does and for how many seconds.
- **VIRT-24** When the agent runs `kvm up` while the run has a VM or one is coming up, the KVM broker shall start no other: `kvm up` shall exit as the start under way ends, or 0 with the VM's description where it is up, but with `--image` it shall exit 1 with an error message saying to run `kvm down` first.
- **VIRT-25** The VMs of the runs that are open on this host, those coming up among them, shall never be more than `hostVms`: if a KVM broker finds no place for the VM that `kvm up` is to start, then it shall start none and have `kvm up` exit 3, before it streams an image, with a message saying that the limit of `hostVms` VMs on the host is reached and that `kvm up` may be run again later; of runs that ask at the same moment for the last places some or all may be refused so. (PoC: lab/062-claims-limit)
- **VIRT-26** If SEC-152 or SEC-153 refuses the image of `kvm up --image`, then the VM's container shall remove the image, and `kvm up` shall exit 1 with an error message naming the check that refused it.
- **VIRT-27** If the `kvm` command cannot fetch the URL or read the file, or an image that is streamed brings no byte for 60 s or is not whole after 30 minutes, or `kvm up` ends before the image is whole, then the KVM broker shall start no VM and leave nothing of the image, and `kvm up`, where it still runs, shall exit 1 with an error message naming the cause; a `kvm up` that ends later shall leave the VM coming up.
- **VIRT-28** When the agent runs `kvm down`, the KVM broker shall end the run's VM, one that is coming up too, and have `kvm down` exit 0 within 30 s, once the VM's container is gone, and each `kvm up` that waits for a VM so ended exit 1 with an error message saying that `kvm down` ended the start; with no VM it shall end nothing and exit 0.
- **VIRT-29** When the agent runs `kvm status`, the KVM broker shall answer, and `kvm` print on its standard output as one JSON object, exiting 0: `vm`, `null` where the run has no VM, else an object whose `state` is `coming up`, with the `seconds` so far, or `up`, with its `image`, `cpus`, `memoryGb`, `diskGb`, open `ssh kvm` `connections` and `idleSeconds` (VIRT-42); `last`, `null` or of the run's last VM that ended when it `ended` and `why` (`kvm down`, VIRT-22, VIRT-39 or VIRT-42); and `host`, with the `vms` there are on the host and `hostVms`.
- **VIRT-30** If the KVM broker does not answer at its address, then `kvm` shall exit 1 with an error message naming the address and saying that a new or a resumed session of the run starts another broker.

#### Reaching the VM

- **VIRT-31** The virtualization plugin shall let the agent reach the VM with `ssh kvm` (and `scp`, `rsync -e ssh`) as the user `agent`, with sudo, through the KVM broker, which relays the connection over an isolated network of the VM's container and the broker's (NET-03) to the VM's SSH port. (PoC: lab/058-reached-network)
- **VIRT-32** If `ssh kvm` is run while the KVM broker does not answer, the run has no VM that is up, or the VM's SSH port does not answer within 60 s, then it shall fail with an error message saying which (to run `kvm up` first, for no VM).

#### The VM and its image

- **VIRT-33** The VM of the project's image shall write to a disk of its own over that image, which stays unchanged, so that several VMs run from one image at once. (PoC: lab/061-default-image-overlay)
- **VIRT-34** The VM's container shall have QEMU start the kernel of the plugin's own Debian 13 image directly, not through the image's boot loader. (PoC: lab/061-default-image-overlay)
- **VIRT-35** The VM's container shall boot each other image, the agent's or a project's, through the image's own boot loader, with a graphics device in the VM, without which Debian's boot loader resets it.
- **VIRT-36** The virtualization plugin shall require of an image that is not its own that it be a qcow2 image that boots through a BIOS boot loader and has an SSH server and cloud-init, which takes from a `CIDATA` disk the users `agent` and `broker`, the SSH key of each and the VM's host key.

#### The VM's end

No experiment confirms the end of an idle VM (VIRT-42, VIRT-43).

- **VIRT-37** When the run's session ends, the VM's container shall be gone, the VM with it, within 10 s, also where the KVM broker was killed before, or, where the sandbox service is away, as soon as it is back (SBX-15). (PoC: lab/057-broker-starts-vm)
- **VIRT-38** If the KVM broker ends while its run is open, then the VM's container shall end within 30 s, the VM with it, and within 60 s the VM shall no longer count against `hostVms`.
- **VIRT-39** When a VM ends by itself (its guest powered off, QEMU failed or met the bound of SEC-154), the KVM broker shall within 10 s no longer have it as the run's, so that the next `kvm up` starts a new one, and keep for `kvm status` when it ended, QEMU's exit status and the last 5 lines of its standard error; where the VM was still coming up, each `kvm up` that waits for it shall exit 1 with an error message saying that QEMU ended and holding the same.
- **VIRT-40** When a VM ends, the VM's container shall remove its disk and its image, and, when the next one of the run starts, first what one that was killed has left; what is left at the session's end goes when the run is deleted for good (SBX-37).
- **VIRT-41** When a run has closed, its VMs shall count against `hostVms` no more, and the next KVM broker that looks for a place shall remove what the plugin kept of them.
- **VIRT-42** When no `ssh kvm` connection has been open to a VM that is up and none of the agent's processes has been in it for `idleMinutes`, the KVM broker shall end the VM, unless `idleMinutes` is 0.
- **VIRT-43** While a VM is up, no `ssh kvm` connection is open and `idleMinutes` is not 0, the KVM broker shall log in to the VM once a minute as the user `broker`, with its own key, and count the processes in the `agent` user's slice of the cgroup tree (all but its systemd manager), or, in a VM without such slices, the processes of the user `agent`, a login that fails counting none, so that a detached process keeps the VM until it ends.

## Logging

### When to log

- **LOG-45** When the KVM broker starts a VM or a VM ends, it shall log one info line naming the run's id, whether the image is the project's or the agent's and, at the end, why it ended.
