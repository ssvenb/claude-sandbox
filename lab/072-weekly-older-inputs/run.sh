#!/usr/bin/env bash
# Writes results/run.log. Needs the repository's own test environment (./install.sh --dev) and Docker. No GitHub.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -B run.py
