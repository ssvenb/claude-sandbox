#!/bin/bash
# On a host with the sandbox installed and KVM: ./run.sh. Without KVM: ../kvm-host/emulated.sh run 058-reached-network
exec "$(dirname "$0")/../kvm-host/run-on-host.sh" 058-reached-network probe.py "$@"
