#!/bin/sh
# lab/004 (ASM-04): the real broker, as root, takes as a mount source a directory the host-side
# container made under a path mounted at its identical host path, and refuses a path that exists only
# inside the container or is named by a different in-container path. Rebuilds the wiki's E2 (a), (b),
# (c) with the broker as root and real binding, and adds (d): a different in-container path that
# also exists on the host, which the broker takes, mounting the host's directory of that name.
set -u
N=004
here=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$here/../.." && pwd)
. "$here/root_broker.sh"
mkdir -p "$here/results"
exec > "$here/results/run.log" 2>&1
uid=$(id -u); gid=$(id -g); st=$HOME/.local/state/lab$N
echo "== lab/$N, $(date -u +%FT%TZ), commit $(git -C "$REPO" rev-parse --short HEAD), docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"
docker tag "$IMG" claude-sandbox-lab$N:latest
rm -rf "$st" /var/tmp/lab004-only-here; mkdir -p "$st/other" "$st/real" "$st/decoy"
echo "the host's own decoy, never written by the services" > "$st/decoy/f"
start_broker
ask="python3 /e/broker_client.py $SOCK"
# The host-side container: S1's flags, $HOME, /tmp and the broker's directory at their own paths;
# /var/tmp is the container's own (A' does not mount it); one more mount at a different path per case.
hsc() {
  docker run --rm --init --user "$uid:$gid" --userns host --network host --cap-drop ALL \
    --security-opt no-new-privileges -e HOME="$HOME" \
    -v "$HOME:$HOME" -v /tmp:/tmp -v "$SOCKDIR:$SOCKDIR" -v "$here:/e:ro" "$@"
}
create() {  # name source -> a sandbox.create's args: the source mounted at /run/x, its file f printed
  printf '{"name":"%s","image":"claude-sandbox-lab004:latest","network":"none","mounts":[{"source":"%s","target":"/run/x"}],"command":["cat","/run/x/f"]}' "$1" "$2"
}
start() { echo "$ask sandbox.start '{\"id\":\"$1\",\"attach\":true}'"; }

echo; echo "(a) a directory the host-side container made under \$HOME, mounted at its own path"
hsc "$IMG" sh -c "mkdir -p $st/run1 && echo written-in-the-host-side-container > $st/run1/f && \
  $ask sandbox.create '$(create lab004-a "$st/run1")' && $(start lab004-a)"
echo "    on the host: $(cat "$st/run1/f")"
echo; echo "(b) a path that exists only inside the container (its own /var/tmp, an allowed root on the host, not mounted)"
hsc "$IMG" sh -c "mkdir -p /var/tmp/lab004-only-here && echo x > /var/tmp/lab004-only-here/f && \
  $ask sandbox.create '$(create lab004-b /var/tmp/lab004-only-here)'"
echo "    on the host: $(ls -d /var/tmp/lab004-only-here 2>&1)"
echo; echo "(c) a host directory named by a different in-container path (/state), not under an allowed root"
hsc -v "$st/other:/state" "$IMG" sh -c "mkdir -p /state/run2 && echo x > /state/run2/f && \
  $ask sandbox.create '$(create lab004-c /state/run2)'"
echo; echo "(d) a host directory ($st/real) mounted at a different in-container path that ALSO exists on the host ($st/decoy)"
hsc -v "$st/real:$st/decoy" "$IMG" sh -c "echo written-in-the-host-side-container > $st/decoy/f && \
  echo \"    in the container, $st/decoy/f: \$(cat $st/decoy/f)\" && \
  $ask sandbox.create '$(create lab004-d "$st/decoy")' && $(start lab004-d)"
echo "    on the host: $st/real/f: $(cat "$st/real/f"); $st/decoy/f: $(cat "$st/decoy/f")"
echo; echo "(e) a symlink the container made, at the same path, pointing at (a)'s directory"
hsc "$IMG" sh -c "ln -s $st/run1 $st/link && $ask sandbox.create '$(create lab004-e "$st/link")'"

for c in a b c d e; do docker rm -f lab004-$c >/dev/null 2>&1; done
stop_broker
docker rmi claude-sandbox-lab$N:latest >/dev/null 2>&1
rm -rf "$st"
echo; echo "== done"
