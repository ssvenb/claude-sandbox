#!/bin/bash
# Brings the lab to the sandbox's virtual machine (kvm up; Docker from Docker's own packages) and runs there: 095 itself, and again 079, 087, 089 and 093. Results come back to results/.
cd "$(dirname "$0")"; IMGS="lab-agw-session:3"; kvm up >/dev/null
ssh kvm 'docker --version >/dev/null 2>&1 || { curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo tee /etc/apt/keyrings/docker.asc >/dev/null; echo "deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null; sudo apt-get update -qq; sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker-ce docker-ce-cli containerd.io >/dev/null 2>&1; sudo usermod -aG docker agent; }; id other >/dev/null 2>&1 || sudo useradd -m other'
ssh kvm 'docker image inspect lab-agw-session:3 >/dev/null 2>&1' || docker save $IMGS | gzip -1 | ssh kvm 'gunzip | docker load >/dev/null'
tar -C .. --exclude results -cf - agentgateway 079-gateway-no-way-round 087-service-without-security 089-into-a-session 093-from-the-host 095-real-host | ssh kvm 'sudo rm -rf /srv/lab && sudo install -d -o agent -m 755 /srv/lab && tar -C /srv/lab -xf -'; mkdir -p results
go() { ssh kvm "cd /srv/lab/$1 && $2 timeout 280 ./run.sh" > "results/$3.log" 2>&1; echo "$1: exit $?"; }
go 095-real-host "" run; [ -n "${ONLY095:-}" ] && exit
[ -n "${NOT079:-}" ] || go 079-gateway-no-way-round "" 079-on-the-vm & go 087-service-without-security "" 087-on-the-vm & wait
go 089-into-a-session "" 089-on-the-vm & go 093-from-the-host "OTHER='sudo -u other'" 093-on-the-vm & wait
