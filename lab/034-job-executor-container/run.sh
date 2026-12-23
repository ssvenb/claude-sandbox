#!/bin/sh
# 034 / ASM-34: a job executor in a run's job container runs today's job runner (jobs.run, copied) on a
# service's request over the run's isolated network: timeout and 64 MiB kills with every process, and
# trivial-job latency against jobs.run in the service's own container. Stand-in host (dind), Engine
# 29.10.2. Writes results/run.log.
set -u
. "$(dirname "$0")/stand.sh"
LOG="$HERE/results/run.log"; mkdir -p "$HERE/results"; : > "$LOG"
log() { echo "$*" | tee -a "$LOG"; }
N=${N:-200}
stand_build
S=st034-29
stand_up "$S" 29 iptables | tee -a "$LOG"
FIX="--user 1000 --cap-drop ALL --security-opt no-new-privileges --read-only --init -v /x:/x:ro"
on "$S" "docker network create --internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated hooks-R >/dev/null
  docker run -d --name job --network hooks-R $FIX py python3 /x/executor.py >/dev/null
  docker run -d --name svc --network hooks-R $FIX py sleep 3600 >/dev/null"
sleep 2
log "executor: $(on "$S" "docker logs job" 2>&1)"
on "$S" "docker exec svc python3 /x/bench.py $N" 2>&1 | tee -a "$LOG"
sleep 1
log "processes left in the job container (ps):"
on "$S" "docker exec job ps -o pid,ppid,pgid,sid,args 2>/dev/null || docker exec job ps" | sed 's/^/  /' | tee -a "$LOG"
log "after 'docker rm -f job' (the run's end), sleeps left in the stand-in: $(on "$S" "docker rm -f job >/dev/null; sleep 1; ps -o args | grep -c '[s]leep 100'")"
log "--- variant b: the executor with a sweep when idle (executor_sweep.py)"
on "$S" "docker run -d --name job --network hooks-R $FIX py python3 /x/executor_sweep.py >/dev/null"; sleep 2
on "$S" "docker exec svc python3 /x/escapee.py" 2>&1 | tee -a "$LOG"; sleep 1
log "executor's log: $(on "$S" "docker logs job" 2>&1 | tr '\n' ' ')"
log "processes left in the job container:"
on "$S" "docker exec job ps -o pid,ppid,pgid,sid,args" | sed 's/^/  /' | tee -a "$LOG"
stand_down "$S"
