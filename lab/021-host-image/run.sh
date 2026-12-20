#!/bin/sh
# ASM-21: build the host image and start each program in it as the user's uid, no capabilities.
set -u
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd)
tag=claude-sandbox-host:lab021; uid=$(id -u); gid=$(id -g)
ctx=/tmp/lab021/ctx; rm -rf /tmp/lab021; mkdir -p $ctx/checkout "$here/results"
cp "$here/Dockerfile" $ctx/
git -C "$repo" archive HEAD | tar -x -C $ctx/checkout
log="$here/results/run.log"; : > "$log"
say() { echo "$@" | tee -a "$log"; }
say "== build ($(date -u +%FT%TZ), commit $(git -C "$repo" rev-parse --short HEAD))"
if docker build --progress=plain --build-arg USER_NAME=$(id -un) --build-arg USER_UID=$uid --build-arg USER_GID=$gid --build-arg USER_HOME=$HOME -t $tag $ctx > "$here/results/build.log" 2>&1; then say "build: ok"; else say "build: FAILED (see build.log)"; tail -30 "$here/results/build.log" | tee -a "$log"; exit 1; fi
say "image: $tag id=$(docker image inspect $tag -f '{{.Id}}') size=$(docker image inspect $tag -f '{{.Size}}') bytes"
say "== each program as --user $uid:$gid --cap-drop ALL --security-opt no-new-privileges --userns host"
run() { docker run --rm --user $uid:$gid --cap-drop ALL --security-opt no-new-privileges --userns host --network host "$@"; }
for cmd in "python3 --version" "uv --version" "/opt/venv/bin/python -c 'import fastapi,uvicorn,httpx,jwt,requests,websockets,google.auth;print(\"venv imports ok, python\",__import__(\"sys\").version.split()[0])'" \
    "git --version" "jq --version" "openssl version" "ssh -V" "openconnect --version" "hostname" \
    "oauth2-proxy --version" "node --version" "npm --version" "claude --version" "ls /opt/web-dist/index.html" \
    "test -s /etc/ssl/certs/ca-certificates.crt && echo ca-certificates bundle present" \
    "python3 -c 'import os;print(\"uid\",os.getuid(),\"euid\",os.geteuid(),open(\"/proc/self/status\").read().split(\"CapEff:\")[1].split()[0],\"= CapEff\")'"; do
  out=$(run $tag sh -c "HOME=/tmp $cmd" 2>&1); rc=$?
  say "[$rc] $cmd -> $(echo "$out" | head -2 | tr '\n' ' ')"
done
say "== versions of the apt packages"
run $tag dpkg-query -W -f '${Package} ${Version}\n' python3 git jq openssl openssh-client openconnect hostname ca-certificates | tee -a "$log"
rm -rf /tmp/lab021
