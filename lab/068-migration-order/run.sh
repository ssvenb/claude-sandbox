#!/usr/bin/env bash
# Runs the experiment on four stand-in hosts side by side and writes results/{once,cuts,open,control}.log. Needs Docker that runs --privileged containers, and the internet for the images; what is shared: ../level2/README.md
set -euo pipefail
cd "$(dirname "$0")"
../level2/registry.sh up
exec python3 -B run.py "$@"
