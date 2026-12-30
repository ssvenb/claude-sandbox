#!/usr/bin/env bash
# Runs the experiment on a stand-in host and writes results/run.log. Needs Docker that runs --privileged containers, and the internet for the images; what is shared: ../level2/README.md
set -euo pipefail
cd "$(dirname "$0")"
../level2/registry.sh up
exec python3 -B run.py
