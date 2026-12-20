#!/bin/sh
# ASM-22: a .venv in a checkout shared by the host and the host-side container, against a container-only
# UV_PROJECT_ENVIRONMENT. Works on a clone of the repository under /tmp/lab022, never on the checkout itself.
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
uid=$(id -u); gid=$(id -g); w=/tmp/lab022; co=$w/checkout
log="$here/results/run.log"; mkdir -p "$here/results"; : > "$log"
say() { echo "$@" | tee -a "$log"; }
rm -rf $w; mkdir -p $w; git clone -q "$repo" $co
docker build -q --target py312 -t lab022:py312 "$here" >/dev/null
docker build -q --target samepy -t lab022:samepy "$here" >/dev/null
ctr() { docker run --rm --user $uid:$gid --cap-drop ALL --userns host -e HOME=/tmp -e UV_LINK_MODE=copy -v $co:$co -w $co "$@" 2>&1; }
hostpy() { (cd $co && .venv/bin/python -c 'import sys, pytest, fastapi; print("host .venv ok:", sys.executable, sys.version.split()[0], "pytest", pytest.__version__)' 2>&1 | tail -1); }
state() { echo "home=$(sed -n 's/^home = //p' $co/.venv/pyvenv.cfg) version=$(sed -n 's/^version_info = //p' $co/.venv/pyvenv.cfg) python->$(readlink $co/.venv/bin/python)"; }
say "host: $(command -v python3) $(python3 --version 2>&1), $(uv --version); container: $(docker run --rm lab022:py312 sh -c 'command -v python3; python3 --version')" 
say "== 1. the host makes the checkout's .venv (uv sync --frozen, its default groups)"
(cd $co && uv sync --frozen -q 2>&1 | tail -3) | tee -a "$log"
say "   $(state)"; say "   $(hostpy)"
say "== 2. the container runs the shared .venv's python as it is"
ctr lab022:py312 $co/.venv/bin/python -c 'print(1)' | head -1 | sed 's/^/   /' | tee -a "$log"
say "== 3. the container runs 'uv run' (its own python) on the shared .venv"
ctr lab022:py312 uv run --frozen python -c 'import sys; print("container uv run ok:", sys.executable, sys.version.split()[0])' | tail -3 | sed 's/^/   /' | tee -a "$log"
say "   .venv now: $(state)"
say "   the host after it: $(hostpy)"
say "== 4. the host makes its .venv again; the container uses UV_PROJECT_ENVIRONMENT=/tmp/cvenv, a path only it has"
(cd $co && rm -rf .venv && uv sync --frozen -q 2>&1 | tail -3) | tee -a "$log"
before=$(cd $co && find .venv -printf '%P %s %T@\n' | sort | sha256sum | cut -c1-16)
say "   host .venv fingerprint before: $before ($(state))"
ctr -e UV_PROJECT_ENVIRONMENT=/tmp/cvenv lab022:py312 sh -c 'uv sync --frozen --no-dev -q && uv run --frozen --no-dev python -c "import sys, fastapi; print(\"container uv run ok:\", sys.executable, sys.version.split()[0], \"fastapi\", fastapi.__version__)"' | tail -3 | sed 's/^/   /' | tee -a "$log"
after=$(cd $co && find .venv -printf '%P %s %T@\n' | sort | sha256sum | cut -c1-16)
say "   host .venv fingerprint after:  $after ($(state))"
say "   the host after it: $(hostpy)"
say "   git status of the checkout: $(cd $co && git status --porcelain | tr '\n' ' ')(empty = clean)"
say "== 5. a container whose python is the host's very path and version (/usr/bin/python3 $(docker run --rm lab022:samepy python3 -V)) on the shared .venv"
ctr lab022:samepy $co/.venv/bin/python -c 'import sys, fastapi; print("shared .venv as it is: ok", sys.version.split()[0])' | tail -1 | sed 's/^/   /' | tee -a "$log"
say "   the container syncs it as the service's runtime would (uv sync --frozen --no-dev):"
ctr lab022:samepy uv sync --frozen --no-dev | tail -2 | sed 's/^/   /' | tee -a "$log"
say "   the host after it: $(hostpy)"
docker image rm lab022:py312 lab022:samepy >/dev/null
rm -rf $w
