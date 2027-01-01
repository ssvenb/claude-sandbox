#!/bin/bash
# On a host with the sandbox installed and KVM: ./run.sh [STARTS] [SECONDS] [MIB] (10, 600, 3000). It needs 5 GB of memory to spare.
exec "$(dirname "$0")/../kvm-host/run-on-host.sh" 073-qemu-limit-one-arena probe.py "$@"
