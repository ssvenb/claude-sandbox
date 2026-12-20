# shellcheck shell=sh
# Root stage: with $VIRTUALIZATION_DOCKER, the sandbox's own Docker daemon, and with
# $VIRTUALIZATION_KVM, /dev/kvm for the agent user.

# Docker: start the sandbox's own daemon. Root here is an unprivileged user on the host (Sysbox maps
# it), and Sysbox gives /var/lib/docker a volume of its own, so dockerd runs as usual.
if [ "${VIRTUALIZATION_DOCKER:-0}" = 1 ] && [ -x /usr/bin/dockerd ]; then
  dockerd >/var/log/dockerd.log 2>&1 &
  _virt_dockerd=$! _virt_i=0
  # Up to 30s; a daemon that exits (no Sysbox under it) ends the wait at once.
  until docker info >/dev/null 2>&1; do
    _virt_i=$((_virt_i + 1))
    if [ "$_virt_i" -ge 30 ] || ! kill -0 "$_virt_dockerd" 2>/dev/null; then
      warn "virtualization: Docker daemon did not start; see /var/log/dockerd.log"
      _virt_dockerd=
      break
    fi
    sleep 1
  done
  [ -z "$_virt_dockerd" ] || echo "🐳 Docker daemon running, this sandbox's own"
  unset _virt_dockerd _virt_i
fi

# KVM: make /dev/kvm usable by the agent user. Many distros ship it 0660 root:kvm, and the host's
# kvm gid rarely matches the container's, so QEMU as 'node' fails with "Could not access KVM kernel
# module: Permission denied". Only root can fix the membership; it grants nothing beyond the device.
if [ "${VIRTUALIZATION_KVM:-0}" = 1 ] && [ -n "${KVM_DEVICE_GID:-}" ]; then
  # Reuse whatever group already holds that gid (the image's own 'kvm', if QEMU's packages made one).
  _virt_kvm_group=$(getent group "$KVM_DEVICE_GID" | cut -d: -f1)
  if [ -z "$_virt_kvm_group" ]; then
    _virt_kvm_group=kvm-host
    groupadd -g "$KVM_DEVICE_GID" "$_virt_kvm_group" 2>/dev/null \
      || warn "virtualization: could not create group $_virt_kvm_group (gid $KVM_DEVICE_GID)"
  fi
  if ! id -nG node | tr ' ' '\n' | grep -qx "$_virt_kvm_group"; then
    usermod -aG "$_virt_kvm_group" node \
      && echo "🖥️  KVM: node added to $_virt_kvm_group (gid $KVM_DEVICE_GID)" \
      || warn "virtualization: could not add node to $_virt_kvm_group"
  fi
  unset _virt_kvm_group
fi
