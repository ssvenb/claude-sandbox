#!/bin/bash
# Every experiment that waits for a machine with KVM, on this one: on-kvm.sh [EXPERIMENT…]. See README.md, "On a real host".
cd "$(dirname "$0")/.."; [ $# -gt 0 ] || set -- 056-device-by-group 057-broker-starts-vm 058-reached-network 059-streamed-image 061-default-image-overlay 063-qemu-address-limit 064-nested-kvm
bad=0; for e in "$@"; do "./$e/run.sh" || { bad=1; echo "== $e FAILED"; }; done; echo; grep -c '^PASS' */results/host.log; grep -H '^FAIL' */results/host.log; exit $bad
