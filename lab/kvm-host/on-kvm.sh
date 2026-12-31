#!/bin/bash
# Every experiment that waits for a machine with KVM, on this one: on-kvm.sh [EXPERIMENT…]. See README.md, "On a real host". YES=1: do not ask.
cd "$(dirname "$0")/.." || exit 2
cat <<'W'
WARNING: this machine may go down. The kernel of the emulated host on which these experiments ran went down five times while VMs ran, twice after a guest, or the whole host, had hung for minutes.
The cause is NOT proven: an emulator's fault is suspected, but it may be KVM itself. Save your work first, and use a machine that may crash.
W
[ "${YES:-}" = 1 ] || { read -rp "Go on? Type yes: " a && [ "$a" = yes ]; } || exit 2
[ $# -gt 0 ] || set -- 056-device-by-group 057-broker-starts-vm 058-reached-network 059-streamed-image 061-default-image-overlay 063-qemu-address-limit 073-qemu-limit-one-arena 074-no-nested-kvm
bad=0; for e in "$@"; do
  "./$e/run.sh" || { bad=1; echo "== $e FAILED"; }
  case $e in 059-*|061-*) LAB_DIRECT=1 LAB_RESULT=host-direct.log "./$e/run.sh" || { bad=1; echo "== $e, the kernel started directly, FAILED"; } ;; esac  # by the image's boot loader above, without it here
done
echo; for e in "$@"; do grep -cH '^PASS' "$e"/results/host*.log; grep -H '^FAIL' "$e"/results/host*.log; done
echo "The lab's images stay: kvm-host/clean.sh --images removes them."; exit $bad
