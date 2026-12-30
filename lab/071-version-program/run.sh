#!/usr/bin/env bash
# Runs the three parts side by side and writes results/{every_file,history,cuts}.log. Needs git, Docker with buildx, and the internet for one image. No GitHub.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -B run.py "$@"
