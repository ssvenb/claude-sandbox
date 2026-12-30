#!/bin/bash
# The machine of 050 to 055: Debian 13 in QEMU, with Docker and Sysbox. OpenShell does not run in a Sysbox container (050's README), which the engineer's sandbox is.
# Uses KVM where /dev/kvm is there, else software emulation (about 15 times slower). Everything it makes is in $VMDIR.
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
[ -f disk.qcow2 ] || q 'genisoimage -quiet -output seed.iso -volid cidata -joliet -rock seed/user-data seed/meta-data && qemu-img create -q -f qcow2 -b base.qcow2 -F qcow2 disk.qcow2 40G'
if [ -c /dev/kvm ]; then ACCEL="-accel kvm -cpu host"; DEV="--device /dev/kvm"; else ACCEL="-accel tcg,thread=multi,tb-size=512 -cpu max"; DEV=; fi
docker rm -f poc-vm poc-ssh >/dev/null 2>&1 || true
docker run -d --name poc-vm $DEV -v "$VMDIR":/vm -w /vm poc-qemu qemu-system-x86_64 $ACCEL -smp 6 -m "$MEM" -nographic -serial file:/vm/serial.log -monitor none \
  -drive file=disk.qcow2,if=virtio,cache=unsafe,discard=unmap -drive file=seed.iso,media=cdrom,readonly=on \
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 -device virtio-net-pci,netdev=n0 -device virtio-rng-pci >/dev/null
# ssh from inside the machine's own network namespace: from docker0's address the guest would answer to its own docker0
docker run -d --name poc-ssh --network container:poc-vm -v "$VMDIR":/vm poc-qemu sleep infinity >/dev/null
echo "started with: $ACCEL"
