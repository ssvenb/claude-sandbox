#!/bin/sh
# ASM-14: a Docker daemon with userns-remap (docker-in-docker: the dind container plays the host, its
# dockerd remaps every container to subuids 10000..59999), the real broker as root on it, and root's
# unit's `docker run` of the host-side container, with and without --userns host.
cd "$(dirname "$0")"; here=$(pwd); repo=$(cd ../.. && pwd)
DIND=docker@sha256:2e5afaf0dca61bfd7da2939d4d446772b9fdcd2f9da0d18a4613d4a454dfb30c   # docker:dind, Docker 29.10.2
PY=python@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14     # python:3.12-slim
mkdir -p results; exec > results/run.log 2>&1
docker rm -f lab014-dind >/dev/null 2>&1
rm -rf /tmp/lab014 && mkdir -p /tmp/lab014/broker
cp "$here"/client.py "$here"/peercred_server.py "$here"/inner.sh /tmp/lab014/
cp "$repo"/src/broker/broker.py "$repo"/src/broker/sandbox_api.py /tmp/lab014/broker/   # the system under test
docker pull -q $PY >/dev/null; docker save $PY -o /tmp/lab014/py.tar
echo "=== start the remapped daemon (dind, privileged)"
docker run -d --privileged --name lab014-dind -e DOCKER_TLS_CERTDIR= -v /tmp/lab014:/lab:ro $DIND sh -c '
  echo dockremap:10000:50000 > /etc/subuid; echo dockremap:10000:50000 > /etc/subgid
  exec dockerd-entrypoint.sh dockerd --userns-remap=default' >/dev/null
for i in $(seq 1 30); do docker exec lab014-dind docker info >/dev/null 2>&1 && break; sleep 1; done
docker exec lab014-dind sh -c '
  apk add -q --no-cache python3 >/dev/null && python3 --version
  delgroup ping; adduser -D -u 999 -h /home/name name && chmod 755 /home/name
  mkdir -p /run/claude-sandbox /usr/local/share/ca-certificates && chmod 755 /run/claude-sandbox
  id=$(docker load -q -i /lab/py.tar | sed "s/.*ID: //") && docker tag $id claude-sandbox-host:name && echo "host-side image claude-sandbox-host:name = $id"'
docker exec lab014-dind sh /lab/inner.sh
docker rm -f lab014-dind >/dev/null; rm -rf /tmp/lab014
