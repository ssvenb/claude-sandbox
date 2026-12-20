#!/bin/sh
# ASM-24: a start-up check comparing a marker file written by install.sh on the host with the same path
# seen inside the container (device and inode) tells a same-path mount from one that is not.
set -u
here=$(cd "$(dirname "$0")" && pwd); mkdir -p "$here/results"
img=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
uid=$(id -u); gid=$(id -g); t=/tmp/lab024
A=$t/home/state    # stands for a root such as $HOME/.local/state/claude-sandbox (on /tmp here)
B=$HOME/.lab024-root  # a root on another filesystem than /tmp (the user's $HOME)
main() {
  echo "# $(date -u +%FT%TZ) docker $(docker version --format '{{.Server.Version}}') kernel $(uname -r)"
  rm -rf $t $B; mkdir -p $A $t/other $t/copy $B
  python3 "$here/write_marker.py" $t/manifest.json $A $B
  cp $A/.claude-sandbox-marker $t/copy/.claude-sandbox-marker   # same content, another inode
  echo "host: df of the two roots: $(stat -f -c %T $A) / $(stat -f -c %T $B)"
  c() { label=$1; shift; echo "[$label]"; docker run --rm --user $uid:$gid -v $t/manifest.json:$t/manifest.json:ro -v "$here:/e:ro" "$@" python3 /e/check_marker.py $t/manifest.json; echo "    exit=$?"; }
  c "1. both roots mounted at their identical paths" -v $A:$A -v $B:$B $img
  c "1b. the same, read-only, with root's unit's flags" -v $A:$A:ro -v $B:$B:ro --userns host --network host --init --cap-drop ALL --security-opt no-new-privileges $img
  c "1c. a parent mounted at its identical path (all of /tmp/lab024 and \$HOME)" -v $t:$t -v $HOME:$HOME $img
  c "2. A not mounted at all" -v $B:$B $img
  c "3. A mounted at a different path (/state)" -v $A:/state -v $B:$B $img
  c "4. another directory with a copy of the marker mounted at A's path" -v $t/copy:$A -v $B:$B $img
  docker volume rm lab024-vol >/dev/null 2>&1
  docker run --rm --mount type=volume,src=lab024-vol,dst=/v -v $t/copy:/c:ro $img sh -c "cp /c/.claude-sandbox-marker /v/ && chmod 755 /v"
  c "5. a named volume (holding a copy of the marker) at A's path" --mount type=volume,src=lab024-vol,dst=$A -v $B:$B $img
  docker volume rm lab024-vol >/dev/null 2>&1
  cp $A/.claude-sandbox-marker "$here/marker"
  docker build -q -t lab024-baked --build-arg ROOT=$A -f "$here/Dockerfile.baked" "$here" >/dev/null && rm -f "$here/marker"
  c "6. the marker baked into the image at A's path" -v $B:$B lab024-baked
  docker rmi lab024-baked >/dev/null 2>&1
  rm -rf $t $B
}
main 2>&1 | tee "$here/results/run.log"
