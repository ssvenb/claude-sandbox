#!/bin/sh
# lab/002 (ASM-02): the real broker, as root, serves sandbox.create and sandbox.start to a host-side
# container run as the user's uid:gid with the broker's socket directory bind-mounted at its own
# path, and closes the connection of a container run as root. Rebuilds the wiki's E2 (a), (f), (g)
# with the broker as root and real binding (E2 ran it as the user with --no-bind).
set -u
N=002
here=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$here/../.." && pwd)
. "$here/root_broker.sh"
mkdir -p "$here/results"
exec > "$here/results/run.log" 2>&1
uid=$(id -u); gid=$(id -g); st=$HOME/.local/state/lab$N
echo "== lab/$N, $(date -u +%FT%TZ), commit $(git -C "$REPO" rev-parse --short HEAD), docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"
echo "user: $(id)"
docker tag "$IMG" claude-sandbox-lab$N:latest
rm -rf "$st"; mkdir -p "$st"
start_broker
ask="python3 /e/broker_client.py $SOCK"
# A host-side container with the S1 flags of research/docker-stack/findings/04-who-starts.md, but only
# the mounts this needs: $HOME and the broker's socket directory at their own paths. No docker socket.
hsc() {  # [docker run flags...] -- command
  docker run --rm --init --userns host --network host -e HOME="$HOME" \
    -v "$HOME:$HOME" -v "$SOCKDIR:$SOCKDIR" -v "$here:/e:ro" "$@"
}
create='{"name":"lab002-agent-1","image":"claude-sandbox-lab002:latest","network":"none","mounts":[{"source":"'$st'/run1","target":"/run/x"}],"command":["sh","-c","cat /run/x/f; id"]}'

echo; echo "(0) baseline: a host process as the user"
python3 "$here/broker_client.py" "$SOCK" host.info '{}'
echo; echo "(a) host-side container --user $uid:$gid --userns host --cap-drop ALL --security-opt no-new-privileges"
hsc --user "$uid:$gid" --cap-drop ALL --security-opt no-new-privileges "$IMG" sh -c "
  id; ls -l /var/run/docker.sock 2>&1 | sed 's/^/    /'
  mkdir -p $st/run1 && echo written-in-the-host-side-container > $st/run1/f
  $ask sandbox.create '$create' && $ask sandbox.start '{\"id\":\"lab002-agent-1\",\"attach\":true}'"
echo "    what docker was handed as that mount's source (the broker's staged bind, not the path):"
docker inspect lab002-agent-1 -f '    {{range .Mounts}}{{.Source}} -> {{.Destination}}{{end}}; label claude-sandbox.owner={{index .Config.Labels "claude-sandbox.owner"}}'
echo; echo "(b) the same container as root (uid 0, Docker's default capabilities: CAP_DAC_OVERRIDE passes the socket's 0600)"
hsc --user 0:0 "$IMG" sh -c "id; $ask host.info '{}'; $ask sandbox.list '{}'"
echo; echo "(c) as root with --cap-drop ALL (no DAC override)"
hsc --user 0:0 --cap-drop ALL "$IMG" sh -c "id; $ask host.info '{}'"
echo; echo "(d) as another uid, 1234:1234"
hsc --user 1234:1234 "$IMG" sh -c "id; $ask host.info '{}'"
echo; echo "(e) the user's uid with another gid, $uid:1234 (the broker checks the uid alone)"
hsc --user "$uid:1234" "$IMG" sh -c "id; $ask host.info '{}'"

docker rm -f lab002-agent-1 >/dev/null 2>&1
stop_broker
docker rmi claude-sandbox-lab$N:latest >/dev/null 2>&1
rm -rf "$st"
echo; echo "== done"
