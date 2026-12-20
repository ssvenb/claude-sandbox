#!/bin/sh
# ASM-19: the web UI's update steps, run inside the host-side container as the user's uid: git pull --ff-only
# in the mounted checkout, then install.sh's in-container part (uv sync into UV_PROJECT_ENVIRONMENT, the web
# UI's build: drivers/web/setup.sh's npm ci && npm run build). Uses lab/021's image (claude-sandbox-host:lab021,
# built by ../021-host-image/run.sh where missing). Works on a clone under $HOME/lab019, never on the checkout.
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
uid=$(id -u); gid=$(id -g); img=claude-sandbox-host:lab021; w=$HOME/lab019; co=$w/checkout
log="$here/results/run.log"; mkdir -p "$here/results"; : > "$log"
say() { echo "$@" | tee -a "$log"; }
docker image inspect $img >/dev/null 2>&1 || "$here/../021-host-image/run.sh" >/dev/null
rm -rf $w; mkdir -p $w
# a local "origin" (a plain repository with a main branch; nothing is pushed), the checkout cloned from it,
# and origin moved two commits ahead
git clone -q "$repo" $w/origin && git -C $w/origin checkout -q -b main
git clone -q -b main $w/origin $co
git -C $w/origin -c user.name=lab -c user.email=lab@example.invalid commit -q --allow-empty -m "lab019: one commit ahead" \
  && echo "lab019 marker" > $w/origin/LAB019 && git -C $w/origin add LAB019 \
  && git -C $w/origin -c user.name=lab -c user.email=lab@example.invalid commit -q -m "lab019: a new file"
ctr() { u=$1; shift; docker run --rm --user $u --cap-drop ALL --security-opt no-new-privileges --userns host --network host \
  -e HOME=$HOME -v $HOME:$HOME -w $co $img sh -c "$*" 2>&1; }
say "checkout HEAD before: $(git -C $co rev-parse --short HEAD), origin/main: $(git -C $w/origin rev-parse --short main)"
say "== (a) git pull --ff-only origin main, as $uid:$gid (the checkout's owner)"
ctr $uid:$gid "git -C $co pull --ff-only origin main" | sed 's/^/   /' | tee -a "$log"
say "   HEAD now: $(git -C $co rev-parse --short HEAD); LAB019 owned by: $(stat -c '%u:%g' $co/LAB019 2>&1); .git/FETCH_HEAD by: $(stat -c '%u:%g' $co/.git/FETCH_HEAD)"
say "== (b) the same pull as another uid (1234:1234), the alternative expected to fail"
ctr 1234:1234 "git -C $co pull --ff-only origin main" | head -4 | sed 's/^/   /' | tee -a "$log"
say "== (b2) the same pull as root in the container (capabilities kept, so past the modes): git's ownership check"
docker run --rm --userns host -e HOME=/root -v $HOME:$HOME $img git -C $co pull --ff-only origin main 2>&1 | head -3 | sed 's/^/   /' | tee -a "$log"
say "== (c) install.sh's environment step, in the container: uv sync --frozen --no-dev --inexact, UV_PROJECT_ENVIRONMENT=$(docker run --rm $img printenv UV_PROJECT_ENVIRONMENT) (the image's venv)"
ctr $uid:$gid "uv sync --project $co --frozen --no-dev --inexact; echo exit \$?" | tail -3 | sed 's/^/   /' | tee -a "$log"
say "   the checkout has a .venv afterwards: $(test -e $co/.venv && echo yes || echo no)"
say "== (c2) a sync that must install something (the dev group, as a uv.lock change would) into the image's root-owned venv"
ctr $uid:$gid "uv sync --project $co --frozen --inexact; echo exit \$?" | tail -3 | sed 's/^/   /' | tee -a "$log"
say "== (c3) the same, into a venv the user owns (UV_PROJECT_ENVIRONMENT=$w/venv, under the mounted \$HOME)"
ctr $uid:$gid "UV_PROJECT_ENVIRONMENT=$w/venv UV_CACHE_DIR=$w/uv-cache uv sync --project $co --frozen --inexact -q; echo exit \$?; $w/venv/bin/python -c 'import pytest, fastapi; print(\"venv ok\")'" | tail -3 | sed 's/^/   /' | tee -a "$log"
say "== (d) the web UI's build in the mounted checkout (setup.sh: cd web && npm ci && npm run build)"
ctr $uid:$gid "cd $co/web && npm ci --no-audit --no-fund >/dev/null 2>&1 && npm run build >/tmp/b.log 2>&1; echo exit \$?; tail -2 /tmp/b.log" | sed 's/^/   /' | tee -a "$log"
say "   web/dist/index.html owned by: $(stat -c '%u:%g' $co/web/dist/index.html 2>&1)"
say "== (e) the whole install.sh --yes --no-launchers in the container, as it is today (what is not the container's)"
ctr $uid:$gid "UV_PROJECT_ENVIRONMENT=$w/venv UV_CACHE_DIR=$w/uv-cache timeout 600 $co/install.sh --yes --no-launchers; echo exit \$?" | tail -12 | sed 's/^/   /' | tee -a "$log"
say "   git status of the checkout: $(git -C $co status --porcelain | tr '\n' ' ')(empty = clean)"
rm -rf $w
