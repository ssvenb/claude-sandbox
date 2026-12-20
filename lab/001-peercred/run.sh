#!/bin/sh
# ASM-01: SO_PEERCRED across a bind-mounted unix socket, host process vs containers (rebuilds the wiki's E1).
set -u
here=$(cd "$(dirname "$0")" && pwd); mkdir -p "$here/results"
img=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
uid=$(id -u); gid=$(id -g)
main() {
  echo "# $(date -u +%FT%TZ) docker $(docker version --format '{{.Server.Version}}') kernel $(uname -r) host uid=$uid gid=$gid"
  for mode in 600 666; do
    d=/tmp/lab001-$mode; rm -rf $d; mkdir -p $d; chmod 755 $d
    python3 "$here/peercred_server.py" $d/s.sock $mode & srv=$!; sleep 1
    run() { docker run --rm -v $d:$d -v "$here:/e:ro" "$@"; }
    python3 "$here/peercred_client.py" $d/s.sock "host process"
    run --user $uid:$gid $img python3 /e/peercred_client.py $d/s.sock "container --user $uid:$gid"
    run --user $uid:$gid --userns host $img python3 /e/peercred_client.py $d/s.sock "container --user $uid:$gid --userns host"
    run --user $uid:$gid --pid host $img python3 /e/peercred_client.py $d/s.sock "container --user $uid:$gid --pid host"
    run --user $uid:$gid --network host --init --cap-drop ALL --security-opt no-new-privileges $img python3 /e/peercred_client.py $d/s.sock "container --user $uid:$gid, A' flags (host net, init, cap-drop ALL, nnp)"
    run --user 1234:1234 $img python3 /e/peercred_client.py $d/s.sock "container --user 1234"
    run $img python3 /e/peercred_client.py $d/s.sock "container as root"
    # what userns-remap / rootless / Sysbox do: a user namespace whose uid 0 maps to 50000 outside
    run --privileged $img unshare --user --map-users=0:50000:1 --map-groups=0:50000:1 --setuid 0 --setgid 0 \
        python3 /e/peercred_client.py $d/s.sock "user namespace: uid 0 inside = 50000 outside"
    wait $srv 2>/dev/null || true
    rm -rf $d
  done
}
main 2>&1 | tee "$here/results/run.log"
