#!/bin/bash
# ASM-90: no KVM needed; Docker alone. Fetches three cloud images (1.5 GB) into $IMAGES (/tmp/kvmlab-images) by their checksums, then attack.py in a container without a network. About 2 minutes after the download.
set -eu
cd "$(dirname "$0")"; IMAGES=${IMAGES:-/tmp/kvmlab-images}; mkdir -p "$IMAGES"
get() { [ -f "$IMAGES/$1" ] || { curl -fsSL -o "$IMAGES/../$1.part" "$3"; echo "$2  $IMAGES/../$1.part" | sha256sum -c -; mv "$IMAGES/../$1.part" "$IMAGES/$1"; }; }
get ubuntu-24.04.img 8b30889c4dd7210ebb9a875fb57ea0a678064afcbeea2c73fc921352dacf8757 https://cloud-images.ubuntu.com/noble/20261215/noble-server-cloudimg-amd64.img &
get fedora-43.qcow2 846574c8a97cd2d8dc1f231062d73107cc85cbbbda56335e264a46e3a6c8ab2f https://download.fedoraproject.org/pub/fedora/linux/releases/43/Cloud/x86_64/images/Fedora-Cloud-Base-Generic-43-1.6.x86_64.qcow2 &
get debian-13-genericcloud.qcow2 439392024a2d372cd83d32f115196f3eec70436ae98a5d3adbf3f9232b1b4369 https://cloud.debian.org/images/cloud/trixie/20261217-2695/debian-13-genericcloud-amd64-20261217-2695.qcow2 &
wait %1; wait %2; wait %3
docker build -q -t kvmlab-060 . >/dev/null
{ echo "# $(date -u +%FT%TZ) $(docker run --rm kvmlab-060 qemu-img --version | head -1), kernel $(uname -r)"; s=0
  docker run --rm --cap-add SYS_PTRACE --network none -v "$PWD:/lab:ro" -v "$IMAGES:/images:ro" kvmlab-060 python3 -I /lab/attack.py || s=$?; echo "exit $s"; } 2>&1 | tee results/run.log
