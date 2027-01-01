# The Docker broker and the stack

The one part of the sandbox that runs as root on the host, and layer 1 of the architecture. `install-host.sh` installs a copy of it that only root can write, in `/usr/local/lib/claude-sandbox`; nothing of the checkout is run as root afterwards.

- **The broker** (`broker.py`, `claude-sandbox-broker.service`) starts, looks at and removes containers, networks and images for the one user it was set up for, and does only what `sandbox_api.py` lists. So that user needs no
  `docker` group, which is root on the host. Its sockets are `/run/claude-sandbox/broker.sock` and, for the stack alone, `/run/claude-sandbox-host/stack.sock`.
- **The stack** (`stack.py`) is the containers of the sandbox's services and drivers, one Docker Compose project, by root's file `/etc/claude-sandbox/compose.yml`. It is made
  of the template `compose.yml` here and of the `containers`, `networks` and `published` of each driver's manifest, which `install-host.sh` renders and leaves beside root's `stack.py`, and of the options that `./install.sh` hands over:
  `of_a_driver()` in `stack.py` lists the fields a container may have, and refuses any other. A change of the template, of those parts of a manifest, or of the broker that the rest of the sandbox relies on, counts up `x-claude-sandbox-version`, so that a clone's `./install.sh` asks for
  `install-host.sh` to be run again. Docker starts the containers at a boot; `sudo docker compose -f /etc/claude-sandbox/compose.yml up -d` brings the newest bugfix, and back what is down.

What it does is in the journal: `sudo journalctl -u claude-sandbox-broker.service`. If a container of the stack is missing, `sudo docker compose -f /etc/claude-sandbox/compose.yml ps --all` shows it, and the same with `up -d` says why.
Its settings are `install-host.sh`'s flags (`sudo ./install-host.sh --help`): the user it serves and the range the containers' networks take their addresses from.
