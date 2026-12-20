#!/bin/sh
# ASM-03: does a passwd entry for the user's uid, written at start or baked in, make pwd.getpwuid succeed?
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
uid=$(id -u); gid=$(id -g); log="$here/results/run.log"; mkdir -p "$here/results"; : > "$log"
say() { echo "$@" | tee -a "$log"; }
for t in base writable baked; do
  docker build -q --target $t --build-arg USER_NAME=$(id -un) --build-arg USER_UID=$uid --build-arg USER_GID=$gid \
    --build-arg USER_HOME=$HOME -t lab003:$t "$here" >/dev/null || { say "build $t failed"; exit 1; }
done
run() { img=$1; shift; docker run --rm --user $uid:$gid --cap-drop ALL --security-opt no-new-privileges --userns host \
  -e HOME=$HOME -v "$repo/plugins/token-auth/plugin.py:/plugin.py:ro" lab003:$img "$@" 2>&1 | tee -a "$log"; }
say "(0) no entry for uid $uid in the image"
run base python3 /lab/probe.py
say "(a0) entrypoint appends to /etc/passwd, as shipped (root 644)"
run base /lab/entry-append.sh python3 /lab/probe.py
say "(a) entrypoint appends to /etc/passwd made world-writable (666) in the image"
run writable /lab/entry-append.sh python3 /lab/probe.py
say "(b) nss_wrapper: LD_PRELOAD=libnss_wrapper.so with its own passwd and group"
run base /lab/entry-nsswrapper.sh python3 /lab/probe.py
say "(c) the entry baked at build time (build args USER_UID=$uid USER_GID=$gid)"
run baked python3 /lab/probe.py
say "versions: $(docker run --rm lab003:base dpkg-query -W -f '${Package} ${Version} ' libnss-wrapper openssh-client)"
docker image rm lab003:base lab003:writable lab003:baked >/dev/null
