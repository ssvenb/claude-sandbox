# Docker and VMs

What a project needs to run containers and virtual machines in its sandbox. It runs as soon as one of its settings is on, in the project's file:

```json
{"plugins": {"virtualization": {"docker": true, "kvm": true}}}
```

| Setting | What it is |
|---|---|
| `docker` | Docker Engine, CLI, compose and buildx, with a daemon of the sandbox's own, never the host's. The sandbox then runs under [Sysbox](https://github.com/nestybox/sysbox), which `sudo ./install-host.sh` installs, and refuses to start without it |
| `kvm` | one VM at a time on the host's KVM, which the agent starts with `kvm up` and reaches with `ssh kvm`; refused where the host has no `/dev/kvm`, or your user's containers cannot open it |
| `image`, `imageSha256` | the URL and the SHA-256 of the qcow2 image that `kvm up` boots, in place of the plugin's Debian 13. It has to boot through a BIOS boot loader and have an SSH server and cloud-init |
| `diskGb`, `imageGb` | the disk of each VM (20 GiB), and the largest image that `kvm up --image` takes (10 GiB) |

What a VM takes of this machine is the machine's to say, in the sandbox's settings (`settings.json`):

```json
{"plugins": {"virtualization": {"hostVms": 2, "cpus": 2, "memoryGb": 4, "idleMinutes": 5}}}
```

| Setting | What it is |
|---|---|
| `hostVms` | how many VMs all sandboxes together may have at once; `kvm up` exits with status 3 where there are as many |
| `cpus`, `memoryGb` | of each VM; QEMU may take 2 GiB more |
| `idleMinutes` | after how long a VM with no `ssh kvm` connection and none of the agent's processes in it is ended; 0: never |

## The VM

- **`kvm up`** starts it, `kvm down` ends it, its disk with it, and `kvm status` says how it is and why the last one ended. It goes with the session too.
- **`kvm up --image URL|FILE [--sha256 HEX]`** boots an image of the agent's, which its own container fetches: so it reaches no more than the agent does.
- **The first start with `kvm` on** builds the image `claude-sandbox-kvm`, with QEMU and the project's image in it, which takes some minutes; later ones find it. What no project uses any more the sandbox removes.
- **After an update from a version before the KVM broker** run `sudo ./install-host.sh` again: a run with `kvm` on says so where it is missing.
- It is for x86-64 hosts.

**Security.** The `docker` group is root in the container, so with Docker no limit inside the container holds (sudo, a branch guard, what a briefing forbids): only what crosses to the host is a boundary. Sysbox keeps that root an unprivileged user on the host.
With `kvm` the sandbox gets no device. The VM runs in a container of its own, which has `/dev/kvm`, no capability, no token and no service on its networks; a broker beside the sandbox starts it, and passes on what goes in. What broke out of QEMU would be there an unprivileged user of the host, outside Sysbox. The VM has no KVM itself.
