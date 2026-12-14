# shellcheck shell=sh
# Agent stage: `ssh vm` into this sandbox's VM, through the broker's socket (bin/vm proxy), with the
# key the broker hands over; and the agent's tools for its VM.

[ -S "${GCP_VM_SOCKET:-/run/gcp-vm/vm.sock}" ] || return 0

# install.sh builds it in; an image from before that has no `ssh vm`, and should say so.
command -v ssh >/dev/null 2>&1 || echo "⚠️  gcp-vm: no ssh in this image; rebuild it (run.sh does) for \`ssh vm\`" >&2

mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
(umask 077 && "$PLUGIN_DIR/bin/vm" key >"$HOME/.ssh/gcp-vm") \
  || echo "⚠️  gcp-vm: the broker handed over no SSH key; \`ssh vm\` will not log in" >&2
# The VM is new each time, its host keys with it: the broker learnt them from the VM's guest
# attributes, and `vm hostkeys` asks it for those of the VM it has now; ssh takes no other (SEC-71).
cat >"$HOME/.ssh/gcp-vm.conf" <<CONF
Host vm
  User agent
  IdentityFile $HOME/.ssh/gcp-vm
  IdentitiesOnly yes
  ProxyCommand $PLUGIN_DIR/bin/vm proxy
  HostKeyAlias vm
  KnownHostsCommand $PLUGIN_DIR/bin/vm hostkeys
  UserKnownHostsFile none
  StrictHostKeyChecking yes
  LogLevel ERROR
  ServerAliveInterval 30
CONF
touch "$HOME/.ssh/config"
grep -qx 'Include gcp-vm.conf' "$HOME/.ssh/config" \
  || { printf 'Include gcp-vm.conf\n\n' | cat - "$HOME/.ssh/config" >"$HOME/.ssh/config.new" \
       && mv "$HOME/.ssh/config.new" "$HOME/.ssh/config"; }
chmod 600 "$HOME/.ssh/config"
echo "☁️  gcp-vm: \`vm up\`, then \`ssh vm\`"

# Its tools (bin/mcp-server: start, status) say what the VM is and how long it lives, the project's
# own briefing on it (GCP_VM_BRIEFING) with them, so the agent's briefing need not.
agent_mcp_server gcp-vm python3 -I "$PLUGIN_DIR/bin/mcp-server"
