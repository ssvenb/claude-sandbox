set -e
export DEBIAN_FRONTEND=noninteractive
curl -fsSL -o /tmp/sysbox.deb https://github.com/nestybox/sysbox/releases/download/v0.7.2/sysbox-ce_0.7.2.linux_amd64.deb
sha256sum /tmp/sysbox.deb
apt-get install -y -qq rsync fuse3 git >/dev/null 2>&1 || true
apt-get install -y /tmp/sysbox.deb 2>&1 | tail -4
docker info -f '{{range $k, $v := .Runtimes}}{{$k}} {{end}}'
docker run --rm --runtime sysbox-runc alpine:3.22 cat /proc/self/uid_map
echo SETUP2-DONE
