# Stand-in hosts: a privileged docker:dind container with its own dockerd = a host's network namespace.
# Sourced by run.sh. Pinned images:
BASE_29=docker:29-dind@sha256:2e5afaf0dca61bfd7da2939d4d446772b9fdcd2f9da0d18a4613d4a454dfb30c   # Engine 29.10.2
BASE_28=docker:28.0.4-dind@sha256:4de6a5668da5d138bf9c18b29d2702e43c8773daee085087ba4fac61a6d34b7f # Engine 28.0.4
BASE_27=docker:27-dind@sha256:aa3df78ecf320f5fafdce71c659f1629e96e9de0968305fe1de670e0ca9176ce # Engine 27.5.1 (before the isolated mode)
PY=python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc
HERE=$(cd "$(dirname "$0")" && pwd)
stand_build() {  # tags lab-stand:28 and lab-stand:29 (dind + nft, python3, setpriv, iproute2)
  docker pull -q "$PY" >/dev/null && docker tag "$PY" lab-py:pinned
  docker build -q --build-arg BASE="$BASE_29" -t lab-stand:29 "$HERE" >/dev/null
  docker build -q --build-arg BASE="$BASE_28" -t lab-stand:28 "$HERE" >/dev/null
  docker build -q --build-arg BASE="$BASE_27" -t lab-stand:27 "$HERE" >/dev/null
}
on() { local n=$1; shift; docker exec "$n" sh -c "$*"; }
on_i() { local n=$1; shift; docker exec -i "$n" sh -c "$*"; }
dockerd_start() {  # name backend
  local b=""; [ "$2" = nftables ] && b="--firewall-backend=nftables"
  docker exec -d "$1" sh -c "exec dockerd $b >>/var/log/dockerd.log 2>&1"
  on "$1" "for i in \$(seq 60); do docker info >/dev/null 2>&1 && exit 0; sleep 0.5; done; tail -5 /var/log/dockerd.log; exit 1"
}
dockerd_stop() { on "$1" 'kill $(cat /var/run/docker.pid); for i in $(seq 60); do [ -e /var/run/docker.pid ] || exit 0; sleep 0.5; done'; }
stand_up() {  # name version(28|29) backend(iptables|nftables) [daemon.json content]
  docker rm -f "$1" >/dev/null 2>&1
  docker run -d --privileged --name "$1" -v "$HERE":/x:ro --entrypoint sh "lab-stand:$2" -c 'sleep infinity' >/dev/null
  [ -n "${4:-}" ] && on "$1" "mkdir -p /etc/docker && echo '${4:-}' > /etc/docker/daemon.json"
  dockerd_start "$1" "$3" || return 1
  docker save lab-py:pinned | on_i "$1" "docker load -q" >/dev/null
  on "$1" "docker tag lab-py:pinned py" || return 1
  echo "# stand-in $1: Engine $(on "$1" "docker version --format '{{.Server.Version}}'"), backend $3, kernel $(uname -r)"
}
stand_down() { docker rm -f "$1" >/dev/null 2>&1; }
# a host process of another, unprivileged uid with no capabilities, in the stand-in's network namespace
as_user() { echo "setpriv --reuid 4242 --regid 4242 --clear-groups --inh-caps=-all --bounding-set=-all $*"; }
