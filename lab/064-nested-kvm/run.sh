#!/bin/bash
# On a host with the sandbox installed and KVM: ./run.sh. Without KVM: ../kvm-host/emulated.sh run 064-nested-kvm
exec "$(dirname "$0")/../kvm-host/run-on-host.sh" 064-nested-kvm probe.py "$@"
