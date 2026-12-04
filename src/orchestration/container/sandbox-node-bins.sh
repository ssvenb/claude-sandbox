#!/bin/sh
# Build-time (root, during docker build): make the commands the sandbox's own npm installed (the
# agent's CLI, playwright-mcp, …) callable from PATH without putting the sandbox's Node there.
#
#   sandbox-node-bins.sh NODE_DIR BIN_DIR
#
# For each command in NODE_DIR/bin but Node's own (node, npm, npx, corepack), BIN_DIR gets one
# of the same name. A script for node becomes a wrapper that runs it with NODE_DIR's node, not the
# `#!/usr/bin/env node` it names: that would find the project's Node, or none. Anything else (a
# native binary) is linked as is. The agent's shell then sees the project's Node alone.
set -eu

[ $# = 2 ] || { echo "usage: sandbox-node-bins.sh NODE_DIR BIN_DIR" >&2; exit 2; }
node_dir=$1 bin_dir=$2
mkdir -p "$bin_dir"

for cmd in "$node_dir"/bin/*; do
  [ -e "$cmd" ] || continue
  name=$(basename "$cmd")
  case "$name" in node | npm | npx | corepack) continue ;; esac
  target=$(readlink -f "$cmd")
  rm -f "$bin_dir/$name"
  if head -c 128 "$target" | head -n 1 | grep -q '^#!.*node'; then
    printf '#!/bin/sh\nexec %s %s "$@"\n' "$node_dir/bin/node" "$target" >"$bin_dir/$name"
    chmod 755 "$bin_dir/$name"
  else
    ln -s "$target" "$bin_dir/$name"
  fi
  echo "🔗 $name"
done
