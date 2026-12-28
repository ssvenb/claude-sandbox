# Security requirements of `plugins/virtualization`

What `plugins/virtualization` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › virtualization

- **VIRT-04** Where `docker` is on, the sandbox shall rely on no limit set inside the container (sudo, the branch guard, a role's briefing's rules): the docker group is root in the container; only the run's tokens and grants limit the agent.
