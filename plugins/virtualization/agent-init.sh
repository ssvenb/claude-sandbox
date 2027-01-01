# shellcheck shell=sh
# Agent stage, with $VIRTUALIZATION_KVM: `ssh kvm` into this sandbox's VM, through the broker (bin/kvm proxy), and the
# briefing on the VM (VIRT-09, briefing.txt). (Docker needs no word: `docker` is on its PATH.)

[ "${VIRTUALIZATION_KVM:-0}" = 1 ] || return 0

mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
# `kvm up` makes the key, in here (SEC-158). The VM is new each time, and its host key with it: the broker made that, and ssh takes no
# other (SEC-159).
cat >"$HOME/.ssh/kvm.conf" <<CONF
Host kvm
  User agent
  IdentityFile $HOME/.ssh/kvm_ed25519
  IdentitiesOnly yes
  ProxyCommand $PLUGIN_DIR/bin/kvm proxy
  HostKeyAlias kvm
  HostKeyAlgorithms ssh-ed25519
  KnownHostsCommand $PLUGIN_DIR/bin/kvm hostkeys
  UserKnownHostsFile none
  StrictHostKeyChecking yes
  LogLevel ERROR
  ServerAliveInterval 30
CONF
touch "$HOME/.ssh/config"
grep -qx 'Include kvm.conf' "$HOME/.ssh/config" \
  || { printf 'Include kvm.conf\n\n' | cat - "$HOME/.ssh/config" >"$HOME/.ssh/config.new" \
       && mv "$HOME/.ssh/config.new" "$HOME/.ssh/config"; }
chmod 600 "$HOME/.ssh/config" "$HOME/.ssh/kvm.conf"
echo "🖥️  virtualization: \`kvm up\`, then \`ssh kvm\`"

# What is said of a VM that nobody uses, the lines with a ~, only where it is ended.
_virt_idle='s/^~//'
[ "${VIRTUALIZATION_IDLE_MINUTES:-5}" != 0 ] || _virt_idle='/^~/d'
sed -e "$_virt_idle" -e "s/@CPUS@/$VIRTUALIZATION_CPUS/; s/@MEMORY_GB@/$VIRTUALIZATION_MEMORY_GB/; s/@DISK_GB@/$VIRTUALIZATION_DISK_GB/" \
  -e "s/@IMAGE_GB@/$VIRTUALIZATION_IMAGE_GB/; s/@IDLE_MINUTES@/$VIRTUALIZATION_IDLE_MINUTES/; s/@HOST_VMS@/$VIRTUALIZATION_HOST_VMS/" \
  "$PLUGIN_DIR/briefing.txt" | agent_brief
unset _virt_idle
