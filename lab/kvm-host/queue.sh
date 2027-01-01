#!/bin/bash
# queue.sh "EXPERIMENT [ARG…]"…: in the emulated host, run.sh of each, one after the other; each one's end in ~/queue.out
cd ~/lab; for j in "$@"; do set -- $j; e=$1; shift; "./$e/run.sh" "$@" > /dev/null 2>&1 </dev/null; s=$?; echo "$(date -u +%T) $e $* exit $s" >> ~/queue.out; done
