# shellcheck shell=sh
# Root stage: with $VIRTUALIZATION_DOCKER, the sandbox's own Docker daemon, and with
# $VIRTUALIZATION_KVM, /dev/kvm for the agent user.

# Docker: start the sandbox's own daemon. Root here is an unprivileged user on the host (Sysbox maps
# it), and Sysbox gives /var/lib/docker a volume of its own, so dockerd runs as usual.
if [ "${VIRTUALIZATION_DOCKER:-0}" = 1 ] && [ -x /usr/bin/dockerd ]; then
  # The sandbox's resolver is a loopback address on its network, which the daemon would leave out of its containers'
  # resolv.conf (VIRT-10). So a dnsmasq of the sandbox's own hands their questions on to it, and to whatever /etc/resolv.conf
  # names later (a VPN's), at an address that is the sandbox's in every network of the daemon's (one kept for
  # documentation, RFC 5737). The option takes the place of those of that file: with its `ndots:0` the daemon would keep
  # names without a dot to itself.
  _virt_dns=192.0.2.53
  if { ip address replace "$_virt_dns/32" dev lo && dnsmasq --conf-file=/dev/null --pid-file=/run/dnsmasq-virtualization.pid \
       --listen-address="$_virt_dns" --bind-interfaces --cache-size=0; } >>/var/log/dockerd.log 2>&1 </dev/null; then
    dockerd --dns "$_virt_dns" --dns-opt timeout:5 >>/var/log/dockerd.log 2>&1 &
  else  # VIRT-11
    warn "virtualization: the resolver for the containers of this sandbox's own Docker did not start: they may not resolve the names the sandbox resolves; see /var/log/dockerd.log"
    dockerd >>/var/log/dockerd.log 2>&1 &
  fi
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
  unset _virt_dockerd _virt_i _virt_dns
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
