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
- **VIRT-05** Where `kvm` is on (default off), the virtualization plugin shall pass the host's `/dev/kvm` through.
- **VIRT-07** Where `kvm` is on, the virtualization plugin shall ship QEMU.
- **VIRT-06** If `kvm` is on and the runtime port answers that the host has no character device `/dev/kvm` (the feature `kvm`, RTM-05), then the virtualization plugin shall stop the run with an error message naming `/dev/kvm`.
- **VIRT-09** Where `kvm` is on, the virtualization plugin shall brief the agent that KVM and QEMU are there and, unless VIRT-12 applies, have the agent user able to open `/dev/kvm` for reading and writing: where `docker` is off, by membership of a group of the device's group ID on the host, as the runtime port answers it (RTM-05); where `docker` is on, by the entry for the agent user that install-host.sh keeps on the host's device (INST-165, INST-166), since under Sysbox a group of the sandbox's is another group on the host.
- **VIRT-12** If `kvm` is on and the agent user cannot open `/dev/kvm` for reading and writing when the sandbox boots, then the virtualization plugin shall warn once, saying so and naming `sudo ./install-host.sh --user NAME` as what sets the access up on the host, and go on with the boot.
