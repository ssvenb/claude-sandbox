#!/bin/sh
# Layer 2, Docker orchestration, container side: the part of the boot that runs as 'node'
# (invoked from entrypoint.sh via `setpriv`).
set -e

SANDBOX_LIB="${SANDBOX_LIB:-/usr/local/lib/sandbox}"

# setpriv kept HOME=/root; reset it so the agent and its tools use the node home dir.
export HOME=/home/node

# Agent stage: what the image put there (the driver interface's), which ends by starting the agent.
# shellcheck source=/dev/null  # whatever the image put there
. "$SANDBOX_LIB/boot/agent-stage.sh"
