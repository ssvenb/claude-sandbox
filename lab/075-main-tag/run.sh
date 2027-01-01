#!/usr/bin/env bash
# Runs the experiment's parts side by side, a stand-in host each, and writes results/<part>.log. One part or some: ./run.sh PART...
# Needs Docker that runs --privileged containers, and the internet for the images; what is shared: ../level2/README.md
set -euo pipefail
cd "$(dirname "$0")"
../level2/registry.sh up
status=0
both() { local pids=() p; for p in "$@"; do python3 -B run.py "$p" >/dev/null 2>"results/$p.err" & pids+=($!); done; for p in "${pids[@]}"; do wait "$p" || status=1; done; }
if [ $# -gt 0 ]; then both "$@"; else  # at most four hosts at a time
  both update boot away install
  both mount env service guard
  both guard_wait waits waits_optional ghcr
  both repeated control
fi
find results -name '*.err' -empty -delete
grep -H "^VERDICT\|^FAIL" results/*.log
exit $status
