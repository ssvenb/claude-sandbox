# Security requirements of `plugins/virtualization`

What `plugins/virtualization` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › virtualization

- **VIRT-04** Where `docker` is on, the sandbox shall rely on no limit set inside the container (sudo, the branch guard, a role's briefing's rules): the docker group is root in the container; only the run's tokens and grants limit the agent.
- **VIRT-13** Where `kvm` is off, the virtualization plugin shall not have `/dev/kvm` passed to the sandbox, whether or not `docker` is on: the host's entry on the device (INST-165) holds for the agent user of every sandbox under Sysbox, so only the missing device keeps such a sandbox from it.
