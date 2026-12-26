# shellcheck shell=sh
# Agent stage: `ssh vm` into this sandbox's VM, through the broker (bin/vm proxy), with the
# key the broker hands over in /run/credentials while the VM exists, new for each VM (VM-73), never
# copied to ~/.ssh; and the agent's tools for its VM.

# The secret by which this container is the broker's (SBX-39): none, no broker.
[ -e "${SANDBOX_HANDED:-/run/claude-sandbox}/plugin-gcp-vm" ] || return 0

# install.sh builds it in; an image from before that has no `ssh vm`, and should say so.
command -v ssh >/dev/null 2>&1 || warn "gcp-vm: no ssh in this image; rebuild it (run.sh does) for \`ssh vm\`"

mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
# The VM is new each time, its host keys with it: the broker learnt them from the VM's guest
# attributes, and `vm hostkeys` asks it for those of the VM it has now; ssh takes no other (SEC-71).
cat >"$HOME/.ssh/gcp-vm.conf" <<CONF
Host vm
  User agent
  IdentityFile /run/credentials/gcp-vm-agent-key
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
