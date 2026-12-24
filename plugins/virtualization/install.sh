#!/bin/sh
# Build-time install (root, during docker build): with $VIRTUALIZATION_DOCKER, Docker Engine; with
# $VIRTUALIZATION_KVM, QEMU (build args, 1 when on, both by default; plugin.py always says which).
set -eu

pkgs=
# KVM: QEMU for the image's own architecture, disk image tools, and cloud-image seeding
# (cloud-localds). No libvirt: its daemon wants far more privilege than a --device mount gives, and
# plain qemu-system covers what an agent needs.
if [ "${VIRTUALIZATION_KVM:-0}" = 1 ]; then
  case "$(dpkg --print-architecture)" in
    amd64) pkgs="$pkgs qemu-system-x86" ;;
    arm64) pkgs="$pkgs qemu-system-arm qemu-efi-aarch64" ;;
    *)     pkgs="$pkgs qemu-system" ;;
  esac
  pkgs="$pkgs qemu-utils ovmf cloud-image-utils"
fi

# Docker: Engine + CLI + compose and buildx from Docker's official apt repo. The daemon runs inside
# the sandbox, which plugin.py starts under Sysbox.
if [ "${VIRTUALIZATION_DOCKER:-0}" = 1 ]; then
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

if [ "${VIRTUALIZATION_DOCKER:-0}" = 1 ]; then
  # The classic overlay2 store: the containerd image store (the default since Docker 29) keeps
  # every image's compressed blobs next to its unpacked layers, about twice the disk for the same
  # build.
  mkdir -p /etc/docker
  echo '{"features":{"containerd-snapshotter":false}}' > /etc/docker/daemon.json
  # The daemon's socket is root:docker 0660; the agent user drives it through the group.
  usermod -aG docker node
fi
