# The Docker broker and the stack

The one part of the sandbox that runs as root on the host, and layer 1 of the architecture. `install-host.sh` installs a copy of it that only root can write, in `/usr/local/lib/claude-sandbox`; nothing of the checkout is run as root afterwards.

- **The broker** (`broker.py`, `claude-sandbox-broker.service`) starts, looks at and removes containers, networks and images for the one user it was set up for, and does only what `sandbox_api.py` lists. So that user needs no
  `docker` group, which is root on the host. Its sockets are `/run/claude-sandbox/broker.sock` and, for the stack alone, `/run/claude-sandbox-host/stack.sock`.
- **The stack** (`stack.py`, `claude-sandbox-stack.service`) is the containers of the sandbox's services and drivers, one Docker Compose project, by root's file `/etc/claude-sandbox/compose.yml`. `install-host.sh` writes that
  file of the template `compose.yml` here and of the `containers`, `networks` and `published` of each driver's manifest: `of_a_driver()` in `stack.py` lists the fields a container may have, and refuses any other.
  A change of the template, of those parts of a manifest, or of the broker that the rest of the sandbox relies on, counts up `x-claude-sandbox-version`, so that `./install.sh` asks for `install-host.sh` to be run again.

What it does is in the journal: `sudo journalctl -u claude-sandbox-broker.service -u claude-sandbox-stack.service`. If a container of the stack is missing, `systemctl status claude-sandbox-stack.service` says why.
Its settings are `install-host.sh`'s flags (`sudo ./install-host.sh --help`): the user it serves and the range the containers' networks take their addresses from.
