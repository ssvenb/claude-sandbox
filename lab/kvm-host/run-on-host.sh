#!/bin/bash
# run-on-host.sh EXPERIMENT PROBE [ARG…]: a probe on this machine, which has the sandbox installed and /dev/kvm; its output to EXPERIMENT/results/$LAB_RESULT (default: host.log).
# Builds the lab's image first where it is not there: about 1 GB with Debian's cloud image (its checksum is checked).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd); E=$HERE/../$1; P=$2; shift 2
[ -S /run/claude-sandbox/broker.sock ] || { echo "the sandbox is not installed here (./install-host.sh, ./install.sh)"; exit 2; }
[ -c /dev/kvm ] || { echo "no /dev/kvm here"; exit 2; }
PY=$(command -v python3.13 || command -v python3); "$PY" -c 'import ssl; exit(not ssl.HAS_PSK)' 2>/dev/null || PY=$(cd "$HERE/../.." && pwd)/.venv/bin/python
sudo docker run --rm --network none --entrypoint test kvmlab-base -s /direct/vmlinuz 2>/dev/null || "$HERE/image.sh"
mkdir -p "$E/results"
export PYTHONDONTWRITEBYTECODE=1
trap '"$HERE/clean.sh" || echo "== something is left: $HERE/clean.sh tries again"' EXIT; trap 'exit 130' INT TERM  # however the probe ends
{ echo "# $(date -u +%FT%TZ) $(basename "$E")/$P $*; LAB_SLOW=${LAB_SLOW:-1}"; "$PY" -I -c 'import runpy, sys; sys.path.insert(0, sys.argv[1]); sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name="__main__")' "$HERE" "$E/$P" "$@"; } 2>&1 | tee "$E/results/${LAB_RESULT:-host.log}"
exit "${PIPESTATUS[0]}"
