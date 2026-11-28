# shellcheck shell=sh
# Root stage: the sudoers rule for what the project allows: everything ($PERMISSIONS_SUDO), or the
# commands of the tools in $PERMISSIONS_TOOLS. Nothing allowed, no rule: sudo refuses. Then, with
# $PERMISSIONS_DOCKER, the sandbox's own Docker daemon, and with $PERMISSIONS_KVM, /dev/kvm for the
# agent user.

_perm_rule=""
if [ "${PERMISSIONS_SUDO:-0}" = 1 ]; then
  _perm_rule=ALL
else
  for _perm_tool in ${PERMISSIONS_TOOLS:-}; do
    case $_perm_tool in
      apt) _perm_cmds="apt apt-get dpkg" ;;
      pip) _perm_cmds="pip pip3" ;;
      chown) _perm_cmds="chown chmod" ;;
      mount) _perm_cmds="mount umount" ;;
      network) _perm_cmds="ip iptables ip6tables" ;;
      *) _perm_cmds=$_perm_tool ;;
    esac
    for _perm_cmd in $_perm_cmds; do
      # sudoers wants full paths; a tool the image lacks is left out rather than break the file.
      _perm_path=$(command -v "$_perm_cmd") || { echo "⚠️  permissions: $_perm_cmd not found" >&2; continue; }
      _perm_rule="${_perm_rule:+$_perm_rule, }$_perm_path"
    done
  done
fi

if [ -n "$_perm_rule" ]; then
  # PEP 668 would refuse a root pip install into Debian's python; this is a throwaway container.
  printf '[global]\nbreak-system-packages = true\n' > /etc/pip.conf
  echo "node ALL=(root) NOPASSWD: $_perm_rule" > /etc/sudoers.d/permissions
  chmod 440 /etc/sudoers.d/permissions
  visudo -cqf /etc/sudoers.d/permissions || { echo "⚠️  permissions: bad sudoers rule, removed" >&2; rm -f /etc/sudoers.d/permissions; }
  echo "🔑 permissions: node may sudo $_perm_rule"
fi
unset _perm_rule _perm_tool _perm_cmds _perm_cmd _perm_path

# Docker: start the sandbox's own daemon. Root here is an unprivileged user on the host (Sysbox maps
# it), and Sysbox gives /var/lib/docker a volume of its own, so dockerd runs as usual.
if [ "${PERMISSIONS_DOCKER:-0}" = 1 ] && [ -x /usr/bin/dockerd ]; then
  dockerd >/var/log/dockerd.log 2>&1 &
  _perm_dockerd=$! _perm_i=0
  # Up to 30s; a daemon that exits (no Sysbox under it) ends the wait at once.
  until docker info >/dev/null 2>&1; do
    _perm_i=$((_perm_i + 1))
    if [ "$_perm_i" -ge 30 ] || ! kill -0 "$_perm_dockerd" 2>/dev/null; then
      echo "⚠️  Docker daemon did not start; see /var/log/dockerd.log" >&2
      _perm_dockerd=
      break
    fi
    sleep 1
  done
  [ -z "$_perm_dockerd" ] || echo "🐳 Docker daemon running, this sandbox's own"
  unset _perm_dockerd _perm_i
fi

# KVM: make /dev/kvm usable by the agent user. Many distros ship it 0660 root:kvm, and the host's
# kvm gid rarely matches the container's, so QEMU as 'node' fails with "Could not access KVM kernel
# module: Permission denied". Only root can fix the membership; it grants nothing beyond the device.
if [ "${PERMISSIONS_KVM:-0}" = 1 ] && [ -n "${KVM_DEVICE_GID:-}" ]; then
  # Reuse whatever group already holds that gid (the image's own 'kvm', if QEMU's packages made one).
  _perm_kvm_group=$(getent group "$KVM_DEVICE_GID" | cut -d: -f1)
  if [ -z "$_perm_kvm_group" ]; then
    _perm_kvm_group=kvm-host
    groupadd -g "$KVM_DEVICE_GID" "$_perm_kvm_group" 2>/dev/null \
      || echo "⚠️  Could not create group $_perm_kvm_group (gid $KVM_DEVICE_GID)" >&2
  fi
  if ! id -nG node | tr ' ' '\n' | grep -qx "$_perm_kvm_group"; then
    usermod -aG "$_perm_kvm_group" node \
      && echo "🖥️  KVM: node added to $_perm_kvm_group (gid $KVM_DEVICE_GID)" \
      || echo "⚠️  Could not add node to $_perm_kvm_group" >&2
  fi
  unset _perm_kvm_group
fi
