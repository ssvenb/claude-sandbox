#!/bin/bash
# In the emulated host alone: the kernel and initrd of Debian's cloud image, taken out of the image itself, into /direct of `kvmlab-base`, for QEMU to start them without GRUB (README.md, "Its crashes").
set -eu
D="sudo docker"; $D image inspect kvmlab-base >/dev/null 2>&1 || "$(dirname "$0")/image.sh"
$D run --rm --entrypoint ls kvmlab-base /direct/initrd >/dev/null 2>&1 && exit 0
command -v qemu-nbd >/dev/null || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends qemu-utils >/dev/null
W=$(mktemp -d); mkdir "$W/m" "$W/c"; sudo modprobe nbd max_part=8
c=$($D create kvmlab-base); $D cp "$c:/base/debian.qcow2" "$W/d.qcow2" >/dev/null; $D rm "$c" >/dev/null
sudo qemu-nbd -r -f qcow2 -c /dev/nbd0 "$W/d.qcow2"; sleep 2; sudo mount -o ro,noload /dev/nbd0p1 "$W/m"
sudo sh -c "cp $W/m/boot/vmlinuz-* $W/c/vmlinuz; cp $W/m/boot/initrd.img-* $W/c/initrd; chmod 444 $W/c/*"; sudo umount "$W/m"; sudo qemu-nbd -d /dev/nbd0 >/dev/null
printf 'FROM kvmlab-base\nCOPY vmlinuz initrd /direct/\n' > "$W/c/Dockerfile"; $D build -q -t kvmlab-base "$W/c"; sudo rm -rf "$W"
