#!/bin/bash
# 096 / A: identity by cable. Needs Docker 28 or later; with Sysbox there, x is also tried in a Sysbox container. All parts at once, about a minute. Logs: results/run-<part>-<kind>.log.
cd "$(dirname "$0")"; . ../envoy-gateway/stand.sh >/dev/null 2>&1 <<<""; image; rm -f results/run.log
KINDS=plain; docker info -f '{{json .Runtimes}}' | grep -q sysbox-runc && KINDS="plain sysbox"
for k in $KINDS; do for p in attack open; do ./part.sh $p $k > /dev/null & done; done; ./part.sh reuse plain >/dev/null & wait; cat results/run-*.log
