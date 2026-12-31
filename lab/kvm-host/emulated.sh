#!/bin/bash
# A whole host for 056 to 064 where /dev/kvm cannot be opened: Debian 13 in QEMU without KVM, whose emulated CPU has AMD's SVM, so that its own kernel's kvm_amd gives it a /dev/kvm (0660 root:kvm). Docker, Sysbox and the
# product are installed in it as on any host. About 15 times slower than a real one: what it shows is what works, never how fast.
#   emulated.sh up                       makes and starts it (about 10 minutes; 5 GB of memory, 8 GB of disk in $VMDIR, /tmp/kvmlab-host)
#   emulated.sh run EXPERIMENT [ARG…]    its run.sh in there; the output comes to EXPERIMENT/results/emulated.log
#   emulated.sh sh COMMAND | down        a command in there | ends it and removes $VMDIR
#   KVM=1 emulated.sh …                  the same with KVM, for one start (see there)
# Needs qemu-system-x86_64, genisoimage and Docker here, not the right to open /dev/kvm.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd); LAB=$(dirname "$HERE"); ROOT=$(dirname "$LAB"); KVM=${KVM:-}
# KVM=1: the same machine with KVM, where /dev/kvm opens for one start alone (#588: the ACL goes as a VM starts): in a directory, at a port and under names of its own
if [ -n "$KVM" ]; then : "${VMDIR:=/tmp/kvmlab-kvm}" "${PORT:=2224}" "${MEM:=6144}"; SLOW=1 CPUS=2 DIRECT= LOG=${LAB_LOG:-kvm-vm.log}; else : "${VMDIR:=/tmp/kvmlab-host}" "${PORT:=2223}" "${MEM:=5120}"; SLOW=15 CPUS=1 DIRECT=1 LOG=emulated.log; fi
H=kvmlab-ssh-$PORT
in_there() { docker exec -i $H ssh -i /vm/key -p "$PORT" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=20 -o ServerAliveInterval=15 lab@127.0.0.1 "$@"; }
push() { tar -C "$LAB" --exclude results --exclude __pycache__ -cf - kvm-host 056-device-by-group 057-broker-starts-vm 058-reached-network 059-streamed-image 060-hostile-images 061-default-image-overlay 063-qemu-address-limit 064-nested-kvm 073-qemu-limit-one-arena 074-no-nested-kvm | in_there 'mkdir -p lab && tar -C lab -xf -'; }
# The product's images of commit 3fe72bbc, by digest
IMAGES='{"claude-sandbox-services":"sha256:d164ecdcdcc4f0ce036e6ee817e7f83c88e44312eff40e2710eab8f920061ab8","claude-sandbox-drivers":"sha256:2ed56a0a98cd2148327565d37f05baf4dccaf7d3ba76d547086299b7eeb5cfdf","claude-sandbox-runs":"sha256:97753170fbc5389c1b4d7f48fc1f59f46ff700d2e73be305591a870cb73493e8"}'
case ${1:-} in
up)
  mkdir -p "$VMDIR/seed"; cd "$VMDIR"
  [ -f base.qcow2 ] || { curl -fsSL -o base.part https://cloud.debian.org/images/cloud/trixie/20261217-2695/debian-13-generic-amd64-20261217-2695.qcow2
    echo "9f1a8c1fbca490070086a4c815400a9e6da6815aabe14cc855f295177feb51b4d24eb88beeafcd8979231f7b0571b03cea264aa4a1c4eb8e18fcbcf8fb953c96  base.part" | sha512sum -c -; mv base.part base.qcow2; }
  printf 'FROM alpine:3.22\nRUN apk add -q openssh-client openssh-keygen\n' | docker build -q -t kvmlab-ssh - >/dev/null
  docker rm -f $H >/dev/null 2>&1 || true; docker run -d --name $H --network host -v "$VMDIR:/vm" kvmlab-ssh sleep infinity >/dev/null
  [ -f key ] || docker exec $H ssh-keygen -q -t ed25519 -N "" -f /vm/key
  printf '#cloud-config\nusers:\n  - {name: lab, uid: 1000, shell: /bin/bash, sudo: "ALL=(ALL) NOPASSWD:ALL", ssh_authorized_keys: ["%s"]}\ngrowpart: {mode: auto, devices: [/]}\n' "$(cat key.pub)" > seed/user-data
  printf 'instance-id: lab1\nlocal-hostname: labvm\n' > seed/meta-data
  genisoimage -quiet -output seed.iso -volid cidata -joliet -rock seed/user-data seed/meta-data
  [ -f disk.qcow2 ] || qemu-img create -q -f qcow2 -b base.qcow2 -F qcow2 disk.qcow2 40G
  start() { qemu-system-x86_64 "$@" -smp 6 -m "$MEM" -display none -serial file:serial.log -monitor unix:mon.sock,server,nowait -daemonize -pidfile qemu.pid \
    -drive file=disk.qcow2,if=virtio,cache=unsafe,discard=unmap -drive file=seed.iso,media=cdrom,readonly=on -netdev "user,id=n0,hostfwd=tcp:127.0.0.1:$PORT-:22" -device virtio-net-pci,netdev=n0 -device virtio-rng-pci; }
  [ ! -e qemu.pid ] || ! kill -0 "$(cat qemu.pid)" 2>/dev/null || { echo "it runs already"; exit 1; }
  if [ -n "$KVM" ]; then
    free=$(awk '/^MemAvailable/ {print int($2 / 1024)}' /proc/meminfo); [ "$free" -ge $((MEM + 4096)) ] || { echo "only $free MiB are free here: a machine of $MEM MiB may be killed as the first of 9216 was (results/kvm-vm-oom.log); MEM=… sets another size"; exit 1; }
    start -accel tcg -cpu max -S; kill "$(cat qemu.pid)"; while [ -e qemu.pid ]; do sleep 0.2; done  # a rehearsal: all but KVM is right
    start -accel kvm -cpu host -no-shutdown  # the one start: QEMU stays, whatever becomes of the machine in it
  else start -accel tcg,thread=multi,tb-size=1024 -cpu max,la57=off; fi
  until in_there true </dev/null 2>/dev/null; do sleep 3; done
  python3 -I "$ROOT/.github/archive.py" make a.tar.gz "$IMAGES"
  in_there 'cat > a.tar.gz' < a.tar.gz; push
  in_there 'sudo bash lab/kvm-host/setup.sh > setup.out 2>&1 && bash lab/kvm-host/product.sh > product.out 2>&1; tail -1 product.out' </dev/null ;;
run)
  push; shift; e=$1; shift; s=0; [ -z "${LAB_DIRECT:-$DIRECT}" ] || in_there "bash lab/kvm-host/direct.sh" </dev/null
  in_there "LAB_SLOW=${LAB_SLOW:-$SLOW} LAB_CPUS=${LAB_CPUS:-$CPUS} LAB_DIRECT=${LAB_DIRECT:-$DIRECT} LAB_RESULT=$LOG lab/$e/run.sh $*" </dev/null || s=$?
  mkdir -p "$LAB/$e/results"; in_there "cat lab/$e/results/$LOG" </dev/null > "$LAB/$e/results/$LOG"; exit $s ;;
sh) shift; in_there "$@" ;;
down) [ -z "$KVM" ] || [ "${GONE_FOR_GOOD:-}" = 1 ] || { echo "a machine with KVM cannot be started again: GONE_FOR_GOOD=1 ends it all the same"; exit 1; }
  kill "$(cat "$VMDIR/qemu.pid")" || true; docker rm -f $H >/dev/null; rm -rf "$VMDIR" ;;
*) sed -n 2,10p "$0"; exit 2 ;;
esac
