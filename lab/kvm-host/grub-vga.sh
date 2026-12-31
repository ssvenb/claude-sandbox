#!/bin/bash
# Debian's cloud image by its GRUB in QEMU without KVM, with -nodefaults alone and with a VGA device beside it: what each has printed after 45 s. Needs Docker and the image kvmlab-base (image.sh).
for n in none VGA; do docker rm -f "kvmlab-vga-$n" >/dev/null 2>&1
  docker run -d --name "kvmlab-vga-$n" --network none kvmlab-base sh -c "qemu-img create -q -f qcow2 -b /base/debian.qcow2 -F qcow2 /tmp/d; exec timeout 100 qemu-system-x86_64 -accel tcg -cpu max -m 768 -nodefaults -display none -serial stdio -no-reboot $([ $n = none ] || echo -device VGA) -drive file=/tmp/d,if=virtio" >/dev/null; done
sleep 45; for n in none VGA; do echo "== graphics: $n; $(docker logs "kvmlab-vga-$n" 2>&1 | wc -l) lines on the serial console, the last:"; docker logs "kvmlab-vga-$n" 2>&1 | tr -cd '\11\12\40-\176' | grep -v '^$' | tail -2 | cut -c1-150; docker rm -f "kvmlab-vga-$n" >/dev/null; done
