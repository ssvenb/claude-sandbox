#!/bin/sh
# lab/015 (ASM-15): a process that cannot reach Docker itself (a container as the user's uid, no
# docker socket, no docker group) builds claude-sandbox-host:<NAME> through the real broker's
# existing image.build op (the context a tar streamed as {"in"} frames), and lists it with
# image.list; a tag outside the broker's pattern is refused. The broker runs as root, as installed.
set -u
N=015
here=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$here/../.." && pwd)
. "$here/root_broker.sh"
mkdir -p "$here/results"
exec > "$here/results/run.log" 2>&1
uid=$(id -u); gid=$(id -g); name=$(id -un); tag="claude-sandbox-host:$name"
echo "== lab/$N, $(date -u +%FT%TZ), commit $(git -C "$REPO" rev-parse --short HEAD), docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"
docker rmi "$tag" >/dev/null 2>&1
start_broker
ask="python3 /e/broker_client.py $SOCK"
hsc() {  # the host-side container's shape: the user's uid, S1's flags, no docker socket
  docker run --rm --init --user "$uid:$gid" --userns host --network host --cap-drop ALL \
    --security-opt no-new-privileges -e HOME=/tmp -v "$SOCKDIR:$SOCKDIR" -v "$here:/e:ro" "$IMG" sh -c "$1"
}
echo; echo "(a) who the client is, and that it has no Docker of its own"
hsc "id; ls -l /var/run/docker.sock 2>&1; command -v docker || echo 'no docker CLI'"
echo; echo "(b) image.build --tag $tag, the context streamed through the broker"
hsc "python3 /e/pack.py /e/context /tmp/ctx.tar && $ask image.build '{\"tag\":\"$tag\",\"labels\":{\"claude-sandbox.lab\":\"015\"}}' /tmp/ctx.tar"
echo; echo "(c) image.list, through the broker"
hsc "$ask image.list '{\"reference\":\"$tag\"}'"
echo; echo "(d) image.build with a tag outside claude-agent / claude-sandbox-* (lab015-host:$name)"
hsc "python3 /e/pack.py /e/context /tmp/ctx.tar && $ask image.build '{\"tag\":\"lab015-host:$name\"}' /tmp/ctx.tar"
echo; echo "(e) what Docker itself holds (read with the docker CLI here, not by the client)"
docker image inspect "$tag" -f '    {{.RepoTags}} {{.Id}} labels={{json .Config.Labels}}' 2>&1
docker image inspect "lab015-host:$name" -f '    {{.RepoTags}}' 2>&1 | sed 's/^/    /'
echo; echo "(f) root (as root's unit would) runs the built image with S1's flags"
docker run --rm --user "$uid:$gid" --userns host --network host --init --cap-drop ALL \
  --security-opt no-new-privileges "$tag" sh -c 'cat /built; id' | sed 's/^/    /'
stop_broker
docker rmi "$tag" >/dev/null 2>&1
echo; echo "== done"
