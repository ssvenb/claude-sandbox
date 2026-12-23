#!/bin/sh
# 032 / ASM-32: a run container that the sandbox service's container made (through the Docker API,
# standing in for the broker) keeps running and writing its output while compose re-creates the
# sandbox service; the new sandbox container finds the run by label, connects itself to the run's
# network again, checks the holder over DIR/sock, and only then serves the run there.
# Engine 29.10.2 with its compose plugin, in a stand-in host. Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
stand_build
S=st032-29-iptables
stand_up "$S" 29 iptables | tee -a "$LOG"
C="docker compose -p st032 -f /x/compose.yml"
log "compose: $(on "$S" "docker compose version")"
on "$S" "mkdir -p /srv/sessions && $C up -d 2>&1" | sed 's/^/  /' | tee -a "$LOG"
sleep 8
state() {
  log "  sandbox container: $(on "$S" "docker ps -a --filter label=com.docker.compose.service=sandbox --format '{{.ID}} {{.Status}}'")"
  log "  run container    : $(on "$S" "docker inspect -f '{{.Id}} running={{.State.Running}} started={{.State.StartedAt}} pid={{.State.Pid}}' run-R1" | cut -c1-12,65-)"
  log "  network cs-R1    : $(on "$S" "docker network inspect -f '{{.Name}} internal={{.Internal}} {{.Options}} members={{range .Containers}}{{.Name}},{{end}}' cs-R1")"
}
log "=== 1. before: compose up, the service started run R1"
state
on "$S" "$C logs --no-log-prefix sandbox" | sed 's/^/    /' | tee -a "$LOG"
log "  DIR/out tail:"; on "$S" "tail -3 /srv/sessions/R1/out" | sed 's/^/    /' | tee -a "$LOG"
T=$(date +%s.%N); log "=== 2. docker compose up -d --force-recreate sandbox (at $T)"
on "$S" "$C up -d --force-recreate sandbox 2>&1" | sed 's/^/  /' | tee -a "$LOG"
sleep 8
log "=== 3. after"
state
log "  new sandbox's log:"; on "$S" "$C logs --no-log-prefix sandbox" | sed 's/^/    /' | tee -a "$LOG"
log "  DIR/out around the re-creation (one line a second, what the run got from 'sandbox:9000' on cs-R1):"
on "$S" "awk -v t=$T '\$1 > t-4 && \$1 < t+8' /srv/sessions/R1/out" | sed 's/^/    /' | tee -a "$LOG"
log "  lines in DIR/out: $(on "$S" "wc -l < /srv/sessions/R1/out"), gaps in tick numbers: $(on "$S" "awk '{if (NR>1 && \$3!=p+1) g++; p=\$3} END{print g+0}' /srv/sessions/R1/out")"
on "$S" "$C down 2>&1; docker rm -f run-R1; docker network rm cs-R1" >/dev/null 2>&1
stand_down "$S"
