# Docker and VMs

What a project needs to run containers and virtual machines in its sandbox. It runs as soon as one of its settings is on, in the project's file:

```json
{"plugins": {"virtualization": {"docker": true, "kvm": false}}}
```

| Setting | What it is |
|---|---|
| `docker` | Docker Engine, CLI, compose and buildx, with a daemon of the sandbox's own, never the host's. The sandbox then runs under [Sysbox](https://github.com/nestybox/sysbox), which `sudo ./install-host.sh` installs, and refuses to start without it |
| `kvm` | the host's `/dev/kvm`, and QEMU; refused where the host has none |

**Security.** The `docker` group is root in the container, so with Docker no limit inside the container holds (sudo, a branch guard, what a briefing forbids): only what crosses to the host is a boundary. Sysbox keeps that root an unprivileged user on the host.
