#!/bin/sh
# lab/008 (ASM-08): with $HOME, /tmp and the broker's directory mounted at their identical paths, the
# real broker (as root) takes every mount source a session's services hand it. One representative of
# each source of the sweep (README.md) is made in the host-side container as the services make it,
# then handed to the broker, one sandbox.create each, then all the accepted ones in one container.
# The checkout (vs-code's plugin directory) is tried twice: under $HOME, and at /workspace, this
# sandbox's checkout, which is outside $HOME.
set -u
N=008
here=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$here/../.." && pwd)
. "$here/root_broker.sh"
mkdir -p "$here/results"
exec > "$here/results/run.log" 2>&1
uid=$(id -u); gid=$(id -g)
H=$HOME/lab008-home              # a lab-only HOME under the user's real one: the broker's root is the real one
checkout=$H/claude-sandbox        # a checkout where README's quick start puts it (~/claude-sandbox)
echo "== lab/$N, $(date -u +%FT%TZ), commit $(git -C "$REPO" rev-parse --short HEAD), docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"
docker tag "$IMG" claude-sandbox-lab$N:latest
rm -rf "$H"; mkdir -p "$H"
start_broker
hsc() {  # the host-side container: S1's flags; $HOME, /tmp, the broker's directory, the checkout at their own paths
  docker run --rm --init --user "$uid:$gid" --userns host --network host --cap-drop ALL \
    --security-opt no-new-privileges -e HOME="$H" -v "$HOME:$HOME" -v /tmp:/tmp -v "$SOCKDIR:$SOCKDIR" \
    -v "$REPO:$REPO:ro" -v "$here:/e:ro" "$IMG" sh -c "$1"
}
echo; echo "The host-side container makes the sources and hands each to the broker (sources held open while it asks)"
hsc "
  python3 /e/make_sources.py $checkout $REPO > /tmp/lab008-sources.tsv
  python3 /e/requests.py claude-sandbox-lab008:latest lab008 < /tmp/lab008-sources.tsv > /tmp/lab008-requests.tsv
  : > /tmp/lab008-accepted
  while IFS='	' read -r key src mode; do
    req=\$(grep \"^\$key	\" /tmp/lab008-requests.tsv | cut -f2-)
    echo \"[\$key] \$src (\$mode)\"
    ls -ld \"\$src\" 2>&1 | sed 's/^/    /'
    said=\$(python3 /e/broker_client.py $SOCK sandbox.create \"\$req\")
    echo \"\$said\"
    case \"\$said\" in *'\"result\"'*) echo \$key >> /tmp/lab008-accepted;; esac
  done < /tmp/lab008-sources.tsv
  echo
  echo \"Every accepted source in one container, started: what each mount shows\"
  python3 /e/requests.py claude-sandbox-lab008:latest lab008 /tmp/lab008-accepted < /tmp/lab008-sources.tsv | cut -f2- > /tmp/lab008-all.json
  python3 /e/broker_client.py $SOCK sandbox.create \"\$(cat /tmp/lab008-all.json)\"
  python3 /e/broker_client.py $SOCK sandbox.start '{\"id\":\"lab008-all\",\"attach\":true}'
  rm -rf /tmp/lab008-*.tsv /tmp/lab008-accepted /tmp/lab008-all.json /tmp/sandbox-vs-code-lab008run-*"
echo; echo "Who owns this sandbox's checkout, and where: $(ls -ld "$REPO")"
docker ps -a --filter name=lab008- -q | xargs -r docker rm -f >/dev/null 2>&1
stop_broker
docker rmi claude-sandbox-lab$N:latest >/dev/null 2>&1
rm -rf "$H"
echo; echo "== done"
