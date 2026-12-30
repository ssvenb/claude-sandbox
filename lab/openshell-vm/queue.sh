# queue.sh "DIR VAR=value" …: in the machine, each after the other; each one's output in DIR.out
[ -f ~/.ghtok ] && export GH_TOKEN=$(cat ~/.ghtok)
for j in "$@"; do set -- $j; d=$1; shift; ( cd ~/lab/$d; env LAB=1 "$@" bash ./run.sh; echo "JOB-END $?" ) > ~/$d.out 2>&1 </dev/null; done; echo QUEUE-END
