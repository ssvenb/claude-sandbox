#!/usr/bin/env bash
# `up -d --wait` beside one-shot containers, by five versions of Compose on this machine's Docker. Writes results/run.log.
set -uo pipefail
cd "$(dirname "$0")"; exec > >(tee results/run.log) 2>&1
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
pids=; V="v5.7.0 v5.7.1 v5.7.2 v5.8.0 v5.8.1"
for v in $V; do (u=https://github.com/docker/compose/releases/download/$v/docker-compose-linux-x86_64; curl -fsSLo "$W/$v" $u && [ "$(sha256sum <"$W/$v" | cut -c1-64)" = "$(curl -fsSL $u.sha256 | cut -c1-64)" ] && chmod +x "$W/$v") & pids+=" $!"; done; wait $pids
B='image: busybox:1.37, init: true'
cat >"$W/used.yml" <<Y
services:
  prepare: {$B, command: sleep 2}
  a: {$B, command: sleep 1000, depends_on: {prepare: {condition: service_completed_successfully}}, healthcheck: {test: "true", interval: 1s}}
Y
sed 's/, depends_on: {.*successfully}}//' "$W/used.yml" >"$W/alone.yml"
sed 's/command: sleep 2/command: "false"/' "$W/used.yml" >"$W/fails.yml"
# the case of docker/compose#14523: two of the one-shot container, the second of which takes longer (told apart by their addresses' order of start)
cat >"$W/two.yml" <<Y
services:
  prepare: {$B, command: ["sh", "-c", "mkdir /s/1 2>/dev/null && exit 0; sleep 6; touch /s/both"], deploy: {replicas: 2}, volumes: [{type: volume, source: s, target: /s}]}
  a: {$B, command: ["sh", "-c", "ls /s; sleep 1000"], depends_on: {prepare: {condition: service_completed_successfully}}, volumes: [{type: volume, source: s, target: /s}]}
volumes: {s: {}}
Y
docker pull -q busybox:1.37 >/dev/null
for case in "used: one container, another depends on it (as a preparing container would be)" "alone: one container that nobody depends on" "fails: one that fails" "two: two replicas, the second slower (#14523)"; do
  f=${case%%:*}; echo "=== $case"
  for v in $V; do
    p=lab049-$f-${v//./}; t=$(date +%s%N)
    "$W/$v" -p "$p" -f "$W/$f.yml" up -d --wait >"$W/out" 2>&1 </dev/null; s=$?
    more=; [ $f = two ] && more="; a started $(docker logs "$p-a-1" 2>&1 | grep -q both && echo 'after both had ended' || echo 'before the second had ended')"
    echo "    $v: exit $s after $(( ($(date +%s%N) - t) / 1000000 )) ms$more$([ $s = 0 ] || echo "; $(tail -1 "$W/out")")"
    "$W/$v" -p "$p" -f "$W/$f.yml" down -t 0 -v >/dev/null 2>&1
  done
done
