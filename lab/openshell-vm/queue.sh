# queue.sh "DIR VAR=value" …: each after the other
for j in "$@"; do set -- $j; d=$1; shift; while pgrep -f '[.]job$' >/dev/null; do sleep 2; done
 printf 'cd lab/%s; env T=200 %s bash ./run.sh; echo JOB-END $?\n' "$d" "$*" > $d.job; bash $d.job > $d.out 2>&1 </dev/null; done; echo QUEUE-END
