#!/bin/sh
# Build-time install (root, during docker build): with $WITH_DOCKER, Docker Engine; with
# $WITH_KVM, `kvm` and what it needs (build args, 1 when on, both by default; plugin.py always says which).
set -eu

pkgs=
# KVM: what `kvm` and `ssh kvm` need, and qemu-img for the agent's own images (VIRT-07). QEMU itself is in the image of the
# VM's container alone (vm.Dockerfile). `kvm` on PATH: /opt/plugins lands later in the build.
if [ "${WITH_KVM:-0}" = 1 ]; then
  pkgs="$pkgs qemu-utils openssh-client"
  ln -sf /opt/plugins/virtualization/bin/kvm /usr/local/bin/kvm
fi

# Docker: Engine + CLI + compose and buildx from Docker's official apt repo. The daemon runs inside
# the sandbox, which plugin.py starts under Sysbox.
if [ "${WITH_DOCKER:-0}" = 1 ]; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
      > /etc/apt/sources.list.d/docker.list
  pkgs="$pkgs docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin"
  pkgs="$pkgs iproute2 dnsmasq-base"  # root-init.sh's: the resolver of the daemon's containers (VIRT-10)
fi

[ -n "$pkgs" ] || exit 0
apt-get update
# shellcheck disable=SC2086  # one argument per package
apt-get install -y --no-install-recommends $pkgs
rm -rf /var/lib/apt/lists/*

if [ "${WITH_DOCKER:-0}" = 1 ]; then
  # The classic overlay2 store: the containerd image store (the default since Docker 29) keeps
  # every image's compressed blobs next to its unpacked layers, about twice the disk for the same
  # build.
  mkdir -p /etc/docker
  echo '{"features":{"containerd-snapshotter":false}}' > /etc/docker/daemon.json
  # The daemon's socket is root:docker 0660; the agent user drives it through the group.
  usermod -aG docker node
fi
