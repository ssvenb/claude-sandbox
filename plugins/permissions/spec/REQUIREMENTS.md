# Requirements of `plugins/permissions`

What `plugins/permissions` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### permissions

- **PERM-01** The permissions plugin shall be available for any agent, enabled by its settings (PLG-05), and grant nothing its settings do not switch on: `.sudo` and `.homeInstalls` default `false`, `.tools` none.
- **PERM-02** Where `.sudo` is `true`, the permissions plugin shall give the agent passwordless `sudo` for every command, whatever `.tools` lists.
- **PERM-03** Where `.tools` lists tools and `.sudo` is not `true`, the permissions plugin shall give the agent passwordless `sudo` for those tools only: `apt` (`apt`, `apt-get`, `dpkg`), `npm`, `pip` (`pip`, `pip3`), `chown` (`chown`, `chmod`), `mount` (`mount`, `umount`), `network` (`ip`, `iptables`, `ip6tables`), `tcpdump`, `strace`.
- **PERM-12** If `.tools` is not a list of tools among `apt`, `npm`, `pip`, `chown`, `mount`, `network`, `tcpdump` and `strace`, then the permissions plugin shall abort the run, naming the tools allowed.
- **PERM-11** Where `.tools` lists a tool the image lacks, the permissions plugin shall build it into the image.
- **PERM-04** Where `.homeInstalls` is `true`, the permissions plugin shall point `npm install -g` (with the project's Node, where the image has one) and `pip install` at the agent's home, so no root is needed.
- **PERM-09** The permissions plugin shall brief the agent on what it may do.
