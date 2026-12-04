# shellcheck shell=sh
# Agent stage: `ssh vm` into this sandbox's VM, through the broker's socket (bin/vm proxy), with the
# key the broker hands over; and the agent's briefing on it.

[ -S "${GCP_VM_SOCKET:-/run/gcp-vm/vm.sock}" ] || return 0

# install.sh builds it in; an image from before that has no `ssh vm`, and should say so.
command -v ssh >/dev/null 2>&1 || echo "⚠️  gcp-vm: no ssh in this image; rebuild it (run.sh does) for \`ssh vm\`" >&2

mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
(umask 077 && "$PLUGIN_DIR/bin/vm" key >"$HOME/.ssh/gcp-vm") \
  || echo "⚠️  gcp-vm: the broker handed over no SSH key; \`ssh vm\` will not log in" >&2
# The VM is new each time, its host key with it, and the broker is the only way to it.
cat >"$HOME/.ssh/gcp-vm.conf" <<CONF
Host vm
  User agent
  IdentityFile $HOME/.ssh/gcp-vm
  IdentitiesOnly yes
  ProxyCommand $PLUGIN_DIR/bin/vm proxy
  StrictHostKeyChecking no
  UserKnownHostsFile /dev/null
  LogLevel ERROR
  ServerAliveInterval 30
CONF
touch "$HOME/.ssh/config"
grep -qx 'Include gcp-vm.conf' "$HOME/.ssh/config" \
  || { printf 'Include gcp-vm.conf\n\n' | cat - "$HOME/.ssh/config" >"$HOME/.ssh/config.new" \
       && mv "$HOME/.ssh/config.new" "$HOME/.ssh/config"; }
chmod 600 "$HOME/.ssh/config"
echo "☁️  gcp-vm: \`vm up\`, then \`ssh vm\`"

[ -n "${AGENT_PROMPT_FILE:-}" ] || return 0
cat >>"$AGENT_PROMPT_FILE" <<EOF2

## Your Google Cloud VM

This sandbox may run one Compute Engine VM (${GCP_VM_MACHINE_TYPE:-n2-standard-4}, nested KVM on:
/dev/kvm works in it), for what this container cannot do. \`vm\` manages it:

- \`vm up\` creates it (or finds it) and waits until \`ssh vm\` works, a minute or two. Then
  \`ssh vm\`, \`scp\`, \`rsync -e ssh\` reach it as the user \`agent\`, with sudo.
- \`vm status\` says what it is; \`vm down\` deletes it. Delete it when you are done.
- It is deleted by itself after 5 minutes with no \`ssh vm\` connection open and none of your
  processes left in it. A job you leave running in it (nohup, tmux) keeps it, even with nothing
  connected; once your processes in it have ended, it goes 5 minutes later. It is deleted 5 hours
  after it started whatever you do, and when this sandbox ends: keep nothing in it you need.
- When the project's quota has no room, \`vm up\` exits 3 and says which quota is full. That is
  not an error to work around: poll \`vm quota\` (exit 0: there is room now; 3: not yet), e.g.
  \`until vm quota >/dev/null; do sleep 60; done\` in the background, then \`vm up\` again.
  \`vm up\` tries every zone of the project's region; exit 4 means none of them has capacity for
  the machine type right now: try again later. \`vm status\` says which zone the VM is in.
EOF2
# What the project tells its agent about its VM (where its disk image is, how to fetch it).
[ -z "${GCP_VM_BRIEFING:-}" ] || printf '\n%s\n' "$GCP_VM_BRIEFING" >>"$AGENT_PROMPT_FILE"
