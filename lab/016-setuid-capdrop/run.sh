#!/bin/sh
# ASM-16: a user-built image run with --user <uid> --cap-drop ALL --security-opt no-new-privileges gains
# nothing beyond the user's uid: a setuid-root binary leaves the euid unchanged, no capabilities held.
set -u
here=$(cd "$(dirname "$0")" && pwd); mkdir -p "$here/results"
uid=$(id -u); gid=$(id -g); tag=lab016-suid:latest
main() {
  echo "# $(date -u +%FT%TZ) docker $(docker version --format '{{.Server.Version}}') kernel $(uname -r) uid=$uid gid=$gid"
  docker build -q -t $tag "$here" >/dev/null || { echo "build failed"; return 1; }; echo "built $tag"
  docker run --rm --entrypoint ls $tag -ln /usr/local/bin/whoami_caps
  r() { label=$1; shift; echo "[$label]"; docker run --rm "$@" $tag /usr/local/bin/whoami_caps; }
  r "A': --user $uid:$gid --cap-drop ALL --security-opt no-new-privileges" --user $uid:$gid --cap-drop ALL --security-opt no-new-privileges
  r "A' + --userns host --network host --init (root's unit's full flags)" --user $uid:$gid --userns host --network host --init --cap-drop ALL --security-opt no-new-privileges
  r "control: --user $uid:$gid --cap-drop ALL (no no-new-privileges)" --user $uid:$gid --cap-drop ALL
  r "control: --user $uid:$gid --security-opt no-new-privileges (default caps)" --user $uid:$gid --security-opt no-new-privileges
  r "control: --user $uid:$gid only (default caps, setuid honoured)" --user $uid:$gid
  echo "[A' flags: the user's own files on a bind mount stay the user's; a root-owned host file stays closed]"
  d=/tmp/lab016; rm -rf $d; mkdir -p $d; echo mine > $d/mine; chmod 600 $d/mine
  docker run --rm --user $uid:$gid --cap-drop ALL --security-opt no-new-privileges -v $d:$d --entrypoint sh $tag -c \
    "cat $d/mine; touch $d/new; ls -ln $d/new | cut -d' ' -f3,4; cat /etc/shadow 2>&1 | head -1"
  rm -rf $d
  echo "[a root-owned 0755 host directory mounted rw (as /run/claude-sandbox is): who can write in it]"
  img=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
  rd=/tmp/lab016-rootdir
  docker run --rm --privileged --pid host $img nsenter -t 1 -m -u -n -i -p sh -c "rm -rf $rd; mkdir -m 755 $rd; chown 0:0 $rd"
  ls -lnd $rd
  for flags in "--cap-drop ALL --security-opt no-new-privileges" "--cap-drop ALL"; do
    echo " flags: --user $uid:$gid $flags"
    docker run --rm --user $uid:$gid $flags -v $rd:$rd $tag /usr/local/bin/whoami_caps $rd/planted.sock | grep -E "euid|create" | sed 's/ | Cap.*//'
  done
  ls -ln $rd
  docker run --rm --privileged --pid host $img nsenter -t 1 -m -u -n -i -p rm -rf $rd
  echo "[a unix socket in a directory bind-mounted read-only: connect still works (so /run/claude-sandbox can be :ro)]"
  d=/tmp/lab016-ro; rm -rf $d; mkdir -p $d
  python3 -c "import socket; s=socket.socket(socket.AF_UNIX); s.bind('$d/s'); s.listen(1); s.settimeout(15); c,_=s.accept(); print('  host server: accepted')" &
  sleep 1
  docker run --rm --user $uid:$gid --cap-drop ALL --security-opt no-new-privileges -v $d:$d:ro --entrypoint python3 $tag -c "import socket; c=socket.socket(socket.AF_UNIX); c.connect('$d/s'); print('  client, mount :ro: connected')"
  wait; rm -rf $d
  docker rmi $tag >/dev/null
}
main 2>&1 | tee "$here/results/run.log"
