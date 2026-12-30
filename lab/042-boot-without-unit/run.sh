#!/usr/bin/env bash
# Runs the experiment and writes results/run.log. Needs Docker that runs --privileged containers, and the internet for the images; what is shared by 040 to 049: ../level2/README.md
set -euo pipefail
cd "$(dirname "$0")"
../level2/registry.sh up
python3 -B run.py "$@"
[ "${1:-}" = quick ] || python3 -B vm.py  # about 20 minutes: a virtual machine, emulated
