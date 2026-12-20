#!/bin/sh
# 033 / ASM-33: a service that holds runs by container id notices a run container's end within 10 s
# (Docker API polled, or a connection the run holds open), and after its own re-creation takes back
# only the runs whose container still runs. In a stand-in host (dind), Engine 29.10.2. Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
stand_build
S=st033-29
stand_up "$S" 29 iptables | tee -a "$LOG"
for poll in 2 5; do
  docker exec "$S" python3 /x/scenario.py $poll 2>&1 | tee -a "$LOG"
  on "$S" "docker rm -f \$(docker ps -aq) >/dev/null; docker network rm st033-run >/dev/null"
done
stand_down "$S"
