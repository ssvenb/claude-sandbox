#!/bin/bash
# 052 / ASM-72: three sandboxes back with their files (1) after stop / new gateway container / start, (2) after SIGKILL of the
# gateway, with stop and start of each in Error. TRIES tries each. Writes results/run.log.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); LOG=$HERE/results/run.log; : > "$LOG"
WORK=$(mktemp -d); . "$HERE/stand.sh"; TRIES=${TRIES:-3}; S="r1 r2 r3"
trap 'stand_down; rm -rf "$WORK"' EXIT
stand_images; log "openshell $OSV, driver from desktop v0.1.15, docker $(docker version -f '{{.Server.Version}}'), kernel $(uname -r)"
gw_config "$WORK/gateway.toml"; gw_start "$WORK/gateway.toml" || exit 1
phase() { "$OSH" sandbox get "$1" -o json 2>/dev/null | jq -r '.phase // .status.phase // "?"' 2>/dev/null; }
phases() { "$OSH" sandbox list 2>/dev/null | awk 'NR>1{printf "%s=%s ", $1, $NF}'; }
settle() { # until each is Ready or Error, 120 s at most
  for i in $(seq 60); do p=$(phases); [ "$(grep -oE '=(Ready|Error)' <<<"$p" | wc -l)" = 3 ] && break; sleep 2; done; echo "$p"; }
works() { sb "$1" true >/dev/null 2>&1; }
# after a kill the phase is not to be trusted at first (it says Ready from before): until each is in Error or runs a command, 90 s at most; the phases as they change
verdicts() { a=$SECONDS; last=; while [ $((SECONDS-a)) -lt 90 ]; do p=$(phases); [ "$p" = "$last" ] || { log "  $((SECONDS-a)) s: $p"; last=$p; }; n=0
  for s in $S; do if grep -q "$s=Error" <<<"$p"; then n=$((n+1)); elif works $s; then n=$((n+1)); fi; done; [ $n = 3 ] && break; sleep 1; done; }
files() { for s in $S; do echo -n "$s: $(sb $s sh -c 'echo "$(cat /sandbox/keep) /tmp:$(cat /tmp/keep) main:$(ps -o etimes= -p $(pgrep -o sleep) | tr -d " ")s"' | tail -1); "; done; }
for s in $S; do "$OSH" sandbox create --name $s --from $AGENT --policy "$HERE/policy.yaml" --no-tty --detach -- sleep infinity >/dev/null 2>&1 & done; wait
log "created: $(settle)"
for t in $(seq "$TRIES"); do
  for s in $S; do sb $s sh -c "echo planned-$t-$s | tee /sandbox/keep > /tmp/keep"; done
  log "== planned restart, try $t"
  a=$SECONDS; for s in $S; do "$OSH" sandbox stop $s >/dev/null 2>&1 & done; wait; log "stopped after $((SECONDS-a)) s: $(phases)"
  docker stop -t 30 $GW >/dev/null; gw_start "$WORK/gateway.toml"; log "new gateway: $(phases)"
  a=$SECONDS; for s in $S; do "$OSH" sandbox start $s >/dev/null 2>&1 & done; wait; log "started after $((SECONDS-a)) s: $(settle)"
  log "files: $(files)"
done
for t in $(seq "$TRIES"); do
  for s in $S; do sb $s sh -c "echo killed-$t-$s | tee /sandbox/keep > /tmp/keep"; done
  log "== SIGKILL of the gateway, try $t"
  docker kill -s KILL $GW >/dev/null; docker start $GW >/dev/null; a=$SECONDS
  for i in $(seq 60); do "$OSH" status >/dev/null 2>&1 && break; sleep 1; done; log "the gateway answers again after $((SECONDS-a)) s; phases from then on, nothing done:"; verdicts; p=$(phases)
  "$OSH" sandbox get r1 2>/dev/null | grep -iE 'reason|not ready|message' | head -2 | cut -c1-240 | tee -a "$LOG"
  log "usable as they are: $(files)"
  a=$SECONDS; for s in $S; do grep -q "$s=Error" <<<"$p" && { "$OSH" sandbox stop $s && "$OSH" sandbox start $s; } >/dev/null 2>&1 & done; wait
  log "repaired after $((SECONDS-a)) s: $(settle)"; log "files: $(files)"
done
