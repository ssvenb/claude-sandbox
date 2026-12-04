#!/bin/sh
# Layer 2, Docker orchestration, container side: the image's entrypoint. It does what any sandbox
# needs whatever runs in it (the agent's user, its workspace, the drop from root), and offers two
# places to run a script during the boot, which the image fills (the driver interface's stages):
#
#   $SANDBOX_LIB/boot/root-stage.sh    sourced here, as root
#   $SANDBOX_LIB/boot/agent-stage.sh   sourced by agent-setup.sh, as 'node': it ends by starting
#                                      what the container is for
#
# It knows no plugin, agent or service.
set -e

SANDBOX_LIB="${SANDBOX_LIB:-/usr/local/lib/sandbox}"

# The agent's user takes the uid of the host user who started the sandbox, so what is mounted from
# the host is its own: a home directory mounted from there holds files only its owner may read, and
# a web server running as a service user (not uid 1000) starts sandboxes too. -xdev: the image's
# files only, never the mounts. Root (rootless docker maps it to the host user) keeps node.
old=$(id -u node)
if [ -n "${HOST_UID:-}" ] && [ "$HOST_UID" != 0 ] && [ "$HOST_UID" != "$old" ]; then
  sed -i "s/^node:\([^:]*\):$old:/node:\1:$HOST_UID:/" /etc/passwd  # not usermod: it re-owns the mounts too
  find /home/node -xdev -user "$old" -exec chown -h node {} +
fi
unset old

# Own the project files for the unprivileged agent user.
find /workspace -xdev -exec chown node:node {} +

# Root stage: the setup that needs root.
if [ -f "$SANDBOX_LIB/boot/root-stage.sh" ]; then
  # shellcheck source=/dev/null  # whatever the image put there
  . "$SANDBOX_LIB/boot/root-stage.sh"
fi

# Hand off to 'node', which the agent's CLI wants to run as (and which owns what is mounted from the
# host). setpriv leaves the env as is, and unlike `su -c` it keeps the session: su starts the
# command in a new one with no controlling terminal, so the agent's TUI never got SIGWINCH and
# garbled after every resize.
exec setpriv --reuid=node --regid=node --init-groups "$SANDBOX_LIB/orchestration/container/agent-setup.sh"
