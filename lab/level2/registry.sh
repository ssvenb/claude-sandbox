#!/usr/bin/env bash
# The lab's registry, one store with two doors, both with TLS: `registry.lab`, where whoever has no login may read and nobody write, and `push.lab`, for `ci` alone (together what a public package of ghcr.io's is). And the stand-in host's image.
# Usage: registry.sh up | down        Its files (a certificate authority of its own, ci's password) lie in $LAB_WORK, outside the repository.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); W=${LAB_WORK:-/tmp/cs-level2}
if [ "${1:-up}" = down ]; then docker rm -fv csl2-registry csl2-push >/dev/null 2>&1 || true; docker volume rm csl2-registry >/dev/null 2>&1 || true; docker network rm csl2 >/dev/null 2>&1 || true; exit; fi
mkdir -p "$W/registry" "$W/docker"; cd "$W"
if [ ! -s ca.crt ]; then
  openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.crt -days 30 -subj "/CN=lab level2 CA" 2>/dev/null
  openssl req -newkey rsa:2048 -nodes -keyout registry/tls.key -out tls.csr -subj "/CN=registry.lab" 2>/dev/null
  openssl x509 -req -in tls.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 30 -out registry/tls.crt -extfile <(echo "subjectAltName=DNS:registry.lab,DNS:push.lab,DNS:localhost") 2>/dev/null
  head -c 18 /dev/urandom | base64 | tr -d '/+=\n' >password
  # bcrypt, by a program of an image that has one
  docker run --rm -i httpd:2.4-alpine htpasswd -niB ci <password | head -1 >registry/htpasswd
  chmod 644 registry/*
fi
docker network inspect csl2 >/dev/null 2>&1 || docker network create csl2 >/dev/null
docker inspect csl2-registry >/dev/null 2>&1 || {
  docker volume create csl2-registry >/dev/null
  tls=(-e REGISTRY_HTTP_ADDR=0.0.0.0:443 -e REGISTRY_HTTP_TLS_CERTIFICATE=/tls/tls.crt -e REGISTRY_HTTP_TLS_KEY=/tls/tls.key -v csl2-registry:/var/lib/registry)
  image=registry:2@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373
  docker create --name csl2-push --network csl2 --network-alias push.lab -p 127.0.0.1:5443:443 "${tls[@]}" -e REGISTRY_AUTH=htpasswd -e REGISTRY_AUTH_HTPASSWD_REALM=lab -e REGISTRY_AUTH_HTPASSWD_PATH=/tls/htpasswd $image >/dev/null
  docker create --name csl2-registry --network csl2 --network-alias registry.lab -p 127.0.0.1:5444:443 "${tls[@]}" -e 'REGISTRY_STORAGE_MAINTENANCE_READONLY={"enabled":true}' $image >/dev/null
  for c in csl2-push csl2-registry; do docker cp -q registry $c:/tls; docker start $c >/dev/null; done; sleep 1; }
cp "$here/Dockerfile" ca.crt docker/ 2>/dev/null
docker build -q -t csl2-host docker >/dev/null
echo "registry.lab up; host image $(docker image inspect -f '{{.Id}}' csl2-host | cut -c8-19)"
