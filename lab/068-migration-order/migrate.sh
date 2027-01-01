#!/usr/bin/env bash
# What a migration script has to do, in its order: the lab's, not the product's. As root: migrate.sh NAME NEW_FOLDER [CUT]     CUT: end after that step, as if cut short there
set -euo pipefail
name=$1 new=$2 cut=${3:-99}
uid=$(id -u "$name") unit=/etc/systemd/system/claude-sandbox-stack.service staged=/run/claude-sandbox-stack
did() { printf '%s  %s\n' "$(date +%T.%N | cut -c1-10)" "$1. $2"; if [ "$cut" = "$1" ]; then echo "CUT after $1"; exit 9; fi; }

# 0. What can fail for others' reasons comes first, while all still runs: the images fetched.
stack=$(python3 -I -B "$new/src/broker/stack.py" render "$new/src/broker/compose.yml" "$uid" "$(id -g "$name")" 10.213.0.0/16 "$(cat "$new/release")")
for image in $(sed -n 's/^ *image: "\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' <<<"$stack" | grep -v @ | sort -u); do docker pull -q "$image" >/dev/null; done
did 0 "the new images fetched"
if [ -e "$unit" ]; then # the sign that this is not done: deleted in step 4, once the home copies have moved
  systemctl disable --now claude-sandbox-stack.service 2>/dev/null
  did 1 "the stack's unit stopped and disabled: no boot runs it from here on"
  docker stop claude-sandbox-agent-1 claude-sandbox-sandbox-1 >/dev/null
  did 2 "the two containers stopped that have the home copies"
  top=$(docker volume inspect -f '{{.Mountpoint}}' "claude-sandbox-$uid")/state
  [ ! -L "$top" ] && [ ! -L "$top/agent" ] && [ ! -L "$top/agent/homes" ] || { echo "a link where the home copies are" >&2; exit 1; }
  if [ -d "$top/agent/homes" ] && [ ! -e "$top/homes" ]; then mv -T "$top/agent/homes" "$top/homes"; fi
  did 3 "the home copies moved: state/agent/homes to state/homes"
  rm "$unit"
  systemctl daemon-reload
  systemctl reset-failed claude-sandbox-stack.service 2>/dev/null || true
  did 4 "the unit deleted, systemd told"
fi
"$new/install-host.sh" --user "$name" </dev/null
did 5 "the new install-host.sh, which brings the stack up"
for mount in $(findmnt -rno TARGET | grep "^$staged/" | sort -r); do umount "$mount"; done
if findmnt -rno TARGET | grep "^$staged/"; then echo "still mounted" >&2; exit 1; fi
rm -rf --one-file-system "$staged"
did 6 "what was staged unmounted, then its directory deleted"
rm -f "$(getent passwd "$name" | cut -d: -f6)/.local/share/systemd/timers/stamp-claude-sandbox-sweep-runs.timer"
did 7 "the stamp of the timer of the version before the stack"
[ "$(docker ps -q --filter label=com.docker.compose.project=claude-sandbox | wc -l)" = "$(docker compose -f /etc/claude-sandbox/compose.yml config --services | wc -l)" ] || { echo "not every container runs" >&2; exit 1; }
did 8 "each container of the file runs"
