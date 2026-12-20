#!/bin/sh
# lab/005 (ASM-05): a unix socket a process in the host-side container listens on, under a same-path
# mount, is reached from an agent container the real broker (as root) mounts it into. Rebuilds the
# wiki's E2 (d) with the broker as root and real binding; adds the socket file itself as the mount's
# source, and the agent container as the user's uid.
set -u
N=005
here=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$here/../.." && pwd)
. "$here/root_broker.sh"
mkdir -p "$here/results"
exec > "$here/results/run.log" 2>&1
uid=$(id -u); gid=$(id -g); st=$HOME/.local/state/lab$N
echo "== lab/$N, $(date -u +%FT%TZ), commit $(git -C "$REPO" rev-parse --short HEAD), docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"
docker tag "$IMG" claude-sandbox-lab$N:latest
rm -rf "$st"; mkdir -p "$st/tools"; cp "$here/unix_connect.py" "$st/tools/"
start_broker
ask="python3 /e/broker_client.py $SOCK"
sockdir=$st/runs/r1/sockets/0   # the shape of the sandbox service's pass_socket directory
create() {  # name source target user -> the agent container connects to TARGET/s.sock
  printf '{"name":"%s","image":"claude-sandbox-lab005:latest","network":"none","user":"%s","mounts":[{"source":"%s","target":"%s","readonly":true},{"source":"%s","target":"/tools","readonly":true}],"command":["python3","/tools/unix_connect.py","%s"]}' \
    "$1" "$4" "$2" "$3" "$st/tools" "$5"
}
echo; echo "The host-side container (S1's flags, \$HOME, /tmp and the broker's directory at their own paths) serves $sockdir/s.sock and asks the broker for three agent containers"
docker run --rm --init --user "$uid:$gid" --userns host --network host --cap-drop ALL \
  --security-opt no-new-privileges -e HOME="$HOME" \
  -v "$HOME:$HOME" -v /tmp:/tmp -v "$SOCKDIR:$SOCKDIR" -v "$here:/e:ro" "$IMG" sh -c "
  python3 /e/unix_server.py $sockdir/s.sock 3 & sleep 1
  ls -ld $sockdir $sockdir/s.sock | sed 's/^/    /'
  echo '(a) its directory mounted read-only at /run/svc, the agent as root (the image default)'
  $ask sandbox.create '$(create lab005-a "$sockdir" /run/svc 0 /run/svc/s.sock)' && $ask sandbox.start '{\"id\":\"lab005-a\",\"attach\":true}'
  echo '(b) the same, the agent as the user ($uid:$gid)'
  $ask sandbox.create '$(create lab005-b "$sockdir" /run/svc "$uid:$gid" /run/svc/s.sock)' && $ask sandbox.start '{\"id\":\"lab005-b\",\"attach\":true}'
  echo '(c) the socket file itself as the source, at /run/one.sock'
  $ask sandbox.create '$(create lab005-c "$sockdir/s.sock" /run/one.sock "$uid:$gid" /run/one.sock)' && $ask sandbox.start '{\"id\":\"lab005-c\",\"attach\":true}'
  wait"
for c in a b c; do docker rm -f lab005-$c >/dev/null 2>&1; done
stop_broker
docker rmi claude-sandbox-lab$N:latest >/dev/null 2>&1
rm -rf "$st"
echo; echo "== done"
