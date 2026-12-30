#!/bin/bash
# On a host with the sandbox installed and KVM: ./run.sh. Without KVM: ../kvm-host/emulated.sh run 056-device-by-group
exec "$(dirname "$0")/../kvm-host/run-on-host.sh" 056-device-by-group probe.py "$@"
