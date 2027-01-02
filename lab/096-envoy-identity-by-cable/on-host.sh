#!/bin/bash
# Brings 096 to the sandbox's VM (needs Docker + Sysbox there already) and runs host-part.sh. Results come back to results/.
set -eu; cd "$(dirname "$0")"; kvm up >/dev/null
tar -C .. -cf - envoy-gateway 096-envoy-identity-by-cable/{*.py,*.sh,config,README.md} | ssh kvm 'sudo rm -rf /srv/lab && sudo install -d -o agent /srv/lab && tar -C /srv/lab -xf -'
ssh kvm 'docker image inspect lab-envoy-stand:1 >/dev/null 2>&1 || docker build -q -t lab-envoy-stand:1 /srv/lab/envoy-gateway >/dev/null'
ssh kvm 'cd /srv/lab/096-envoy-identity-by-cable && ./host-part.sh' 2>&1 | tail -4
mkdir -p results; ssh kvm 'cd /srv/lab/096-envoy-identity-by-cable/results && tar -cf - host-*.log' | tar -C results -xf -
echo "got: $(ls results/host-*.log)"
