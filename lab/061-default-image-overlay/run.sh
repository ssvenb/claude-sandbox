#!/bin/bash
# On a host with the sandbox installed and KVM: ./run.sh. Without KVM: ../kvm-host/emulated.sh run 061-default-image-overlay
exec "$(dirname "$0")/../kvm-host/run-on-host.sh" 061-default-image-overlay probe.py "$@"
