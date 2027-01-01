#!/bin/bash
# The speed half of ASM-89, without KVM and without the product: throughput.sh [GiB] (2). Four containers on networks of the kinds of the product's: a web server and "the agent" on an outbound one, the agent and
# "the plugin's process" on an isolated one, that and "the VM's container" on another. The agent downloads and streams at once; the VM's container writes into a volume and works out the SHA-256. Three times; each sum is compared.
set -eu
cd "$(dirname "$0")"; G=${1:-2}; L=kvmlab59; I=${LAB_IMAGE:-kvmlab-base}
down() { docker rm -fv $L-web $L-agent $L-process $L-vm >/dev/null 2>&1 || true; docker network rm $L-out $L-agents $L-reached >/dev/null 2>&1 || true; docker volume rm $L-web $L-v >/dev/null 2>&1 || true; }
down; trap down EXIT
iso="--internal -o com.docker.network.bridge.gateway_mode_ipv4=isolated"
docker network create $L-out >/dev/null; docker network create $iso --subnet 10.213.250.0/28 $L-agents >/dev/null; docker network create $iso --subnet 10.213.250.16/28 $L-reached >/dev/null
docker volume create $L-web >/dev/null; docker volume create $L-v >/dev/null
docker run -d --name $L-web --network $L-out -v $L-web:/w -w /w $I sh -c "head -c ${G}G /dev/urandom > disk.img; sha256sum disk.img > sum; exec python3 -m http.server 80" >/dev/null
until SUM=$(docker exec $L-web cut -d' ' -f1 sum 2>/dev/null) && [ -n "$SUM" ]; do sleep 1; done
docker run -d --name $L-agent --network $L-out -v "$PWD:/lab:ro" $I sleep 1d >/dev/null; docker network connect $L-agents $L-agent
docker run --rm -v $L-v:/v $I chmod 777 /v
bad=0
for n in 1 2 3; do
  docker rm -f $L-vm $L-process >/dev/null 2>&1 || true
  docker run -d --name $L-vm --network $L-reached --ip 10.213.250.18 --user 1234:1234 --cap-drop ALL --security-opt no-new-privileges -v $L-v:/v -v "$PWD/../kvm-host:/lab:ro" $I python3 -I /lab/vm.py '{"image": "stream", "subnet": "10.213.250.16/28", "only_receive": true}' - >/dev/null
  docker run -d --name $L-process --network $L-agents --ip 10.213.250.3 --user 1234:1234 --cap-drop ALL --security-opt no-new-privileges -v "$PWD:/lab:ro" $I python3 -I /lab/relay.py s3cret 10.213.250.0/28 10.213.250.18 >/dev/null
  docker network connect $L-reached $L-process
  until docker logs $L-vm 2>&1 | grep -q listening && docker logs $L-process 2>&1 | grep -q relay; do sleep 0.2; done
  said=$(docker exec $L-agent python3 -I /lab/vm-client.py 10.213.250.3 s3cret send http://$L-web/disk.img "$SUM")
  echo "stream $n: $said"; docker logs $L-vm 2>&1 | grep received || true
  echo "$said" | grep -q "\"sha256\": \"$SUM\", \"ok\": true" || { echo "NOT unchanged"; bad=1; }
  echo "$said" | python3 -c 'import json, sys; sys.exit(json.load(sys.stdin)["MB_s"] < 100)' || { echo "under 100 MB/s"; bad=1; }
done
echo "exit $bad"; exit $bad
