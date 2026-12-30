#!/bin/bash
# On a host with the sandbox installed and KVM: ./run.sh. Without KVM: ../kvm-host/emulated.sh run 059-streamed-image
exec "$(dirname "$0")/../kvm-host/run-on-host.sh" 059-streamed-image probe.py "$@"
