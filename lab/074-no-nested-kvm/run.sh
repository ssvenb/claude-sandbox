#!/bin/bash
# On a host with the sandbox installed and KVM: ./run.sh. Without KVM: ../kvm-host/emulated.sh run 074-no-nested-kvm
exec "$(dirname "$0")/../kvm-host/run-on-host.sh" 074-no-nested-kvm probe.py "$@"
