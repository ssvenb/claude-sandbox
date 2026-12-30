#!/bin/bash
# On a host with the sandbox installed and KVM: ./run.sh. Without KVM: ../kvm-host/emulated.sh run 057-broker-starts-vm
exec "$(dirname "$0")/../kvm-host/run-on-host.sh" 057-broker-starts-vm probe.py "$@"
