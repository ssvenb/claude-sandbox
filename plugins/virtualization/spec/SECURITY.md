# Security requirements of `plugins/virtualization`

What `plugins/virtualization` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › virtualization

- **VIRT-04** Where `docker` is on, the sandbox shall rely on no limit set inside the container (sudo, the branch guard, a role's briefing's rules): the docker group is root in the container; only the run's tokens and grants limit the agent.
- **SEC-150** The VM's container shall run as the user's uid with the group ID of the host's `/dev/kvm` (RTM-05), with no capability and no way to gain one, with `/dev/kvm` as its one device of the host's, a volume of the plugin's own for the run (SBX-37) as its one mount, no token, no key of the sandbox's and no service on its networks, so that what breaks out of QEMU lands there, outside the user namespace of a sandbox under Sysbox and as an unprivileged user. (PoC: lab/056-device-by-group)
- **SEC-151** The VM's container shall listen at its address on the network that it shares with the KVM broker alone (NET-03), and at none on its outbound network, which every local user of the host reaches (SEC-113). (PoC: lab/058-reached-network)
- **SEC-152** If a connection to the program in the VM's container that starts and ends QEMU does not bring first the secret of 32 random bytes that the KVM broker made for that container, then the program shall end it without carrying anything out, since the guest's own connections come from that container too.
- **SEC-153** While the VM's container receives an image of the agent's, it shall refuse it once it is larger than `imageGb`, and, before anything reads what is in it, if its SHA-256 is not the one that `--sha256` gives.
- **SEC-154** Before QEMU starts with an image that is not the plugin's own, the VM's container shall refuse it if it is no qcow2 image, names a backing file or an external data file, holds a snapshot, has a virtual size over `diskGb`, or takes more than 30 s of CPU time or 2 GiB of memory to be looked at. (PoC: lab/060-hostile-images)
- **SEC-155** The VM's container shall bound QEMU's address space to the VM's memory and 2 GiB, and always start QEMU with `MALLOC_ARENA_MAX=1` with that bound, without which the bound ends QEMU as it starts or under load. (PoC: lab/073-qemu-limit-one-arena)
- **SEC-156** The KVM broker shall pass an image of the agent's on without reading, keeping or writing to a file anything of it, and neither it nor the VM's container shall fetch a URL that the agent names.
- **SEC-157** The VM's container shall take hardware virtualization away from the VM's CPU (`vmx=off` on an Intel CPU, `svm=off` on an AMD one), so that no KVM works in the VM, whatever image it boots; `svm=off` is untested. (PoC: lab/074-no-nested-kvm)
- **SEC-158** The `kvm` command shall make the agent's SSH key in the agent's own container and hand the KVM broker its public half alone, and the KVM broker shall make its own login key, which never leaves its container, so that no credential enters the agent's container for the VM (SEC-10).
- **SEC-159** The KVM broker shall make the host key of each VM anew and hand it to that VM alone, and `ssh kvm` and the broker's logins shall accept no other.
