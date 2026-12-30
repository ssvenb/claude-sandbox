#!/bin/bash
# On a host with the sandbox installed and KVM: ./run.sh. Without KVM: ../kvm-host/emulated.sh run 063-qemu-address-limit
exec "$(dirname "$0")/../kvm-host/run-on-host.sh" 063-qemu-address-limit probe.py "$@"
