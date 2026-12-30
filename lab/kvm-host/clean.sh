#!/bin/bash
# What a probe that was cut short has left: the containers, networks and volumes of the lab's own runs (names with `lab-`, runs ab00xx), and nothing else.
D="sudo docker"
for c in $($D ps -aq --filter name=lab- ) $($D ps -aq --filter label=claude-sandbox.run | while read -r c; do $D inspect -f '{{index .Config.Labels "claude-sandbox.run"}} {{.Id}}' "$c" | grep '^ab00' | cut -d' ' -f2; done); do $D rm -f "$c" >/dev/null 2>&1; done
for n in $($D network ls --format '{{.Name}}' | grep -E 'lab-(reached|agents)'); do $D network rm "$n" >/dev/null; done
$D ps -a --format '{{.Names}}' | grep -vE '^claude-sandbox-[a-z-]+-1$'; $D network ls --format '{{.Name}}' | grep lab-; echo "clean"
