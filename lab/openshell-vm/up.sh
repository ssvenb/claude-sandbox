#!/bin/bash
# The machine of 050 to 055: Debian 13 in QEMU, with Docker and Sysbox. OpenShell does not run in a Sysbox container (050's README), which the engineer's sandbox is.
# `up.sh prepare` fetches and makes everything; `up.sh` then starts it, with KVM or not at all (EMULATE=1: emulation, about 15 times slower).
# Needs qemu-system-x86_64 here and the right to open /dev/kvm. Everything it makes is in $VMDIR.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd); LAB=$(dirname "$HERE"); VMDIR=${VMDIR:-/tmp/poc/vm}; MEM=${MEM:-4096}; mkdir -p "$VMDIR/seed"; cd "$VMDIR"
printf 'FROM debian:trixie-slim\nRUN apt-get update && apt-get install -y --no-install-recommends qemu-system-x86 qemu-utils genisoimage openssh-client && rm -rf /var/lib/apt/lists/*\n' | docker build -q -t poc-qemu - >/dev/null
U=https://cloud.debian.org/images/cloud/trixie/latest
[ -f base.qcow2 ] || { curl -fsSL -o base.part $U/debian-13-genericcloud-amd64.qcow2; curl -fsSL $U/SHA512SUMS | awk '$2=="debian-13-genericcloud-amd64.qcow2"{print $1"  base.part"}' | sha512sum -c -; mv base.part base.qcow2; }
q() { docker run --rm --user 0 -v "$VMDIR":/vm -w /vm poc-qemu sh -c "$1"; }
[ -f key ] || q 'ssh-keygen -q -t ed25519 -N "" -f key; chmod 644 key.pub'
cat > seed/user-data <<C
#cloud-config
users:
  - {name: lab, uid: 1000, shell: /bin/bash, sudo: "ALL=(ALL) NOPASSWD:ALL", ssh_authorized_keys: ["$(cat key.pub)"]}
growpart: {mode: auto, devices: [/]}
C
printf 'instance-id: lab1\nlocal-hostname: labvm\n' > seed/meta-data
[ -f disk.qcow2 ] || q 'genisoimage -quiet -output seed.iso -volid cidata -joliet -rock seed/user-data seed/meta-data && qemu-img create -q -f qcow2 -b base.qcow2 -F qcow2 disk.qcow2 40G && chown $(stat -c %u:%g /vm) disk.qcow2 seed.iso'
[ "${1:-}" = prepare ] && { echo "prepared; ./up.sh starts it"; exit 0; }
[ ! -e qemu.pid ] || ! kill -0 "$(cat qemu.pid)" 2>/dev/null || { echo "it runs already"; exit 1; }
# one open of the device, by QEMU itself: access to it may be there for a moment only. No silent fall-back: EMULATE=1 asks for emulation.
if [ -n "${EMULATE:-}" ]; then ACCEL="-accel tcg,thread=multi,tb-size=512 -cpu max"; else ACCEL="-accel kvm -cpu host"; fi
qemu-system-x86_64 $ACCEL -smp 6 -m "$MEM" -display none -serial file:serial.log -monitor none -daemonize -pidfile qemu.pid \
  -drive file=disk.qcow2,if=virtio,cache=unsafe,discard=unmap -drive file=seed.iso,media=cdrom,readonly=on \
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 -device virtio-net-pci,netdev=n0 -device virtio-rng-pci || { echo "NOT started: $ACCEL"; exit 1; }
docker rm -f poc-ssh >/dev/null 2>&1 || true
docker run -d --name poc-ssh --network host -v "$VMDIR":/vm poc-qemu sleep infinity >/dev/null
echo "started with: $ACCEL"
