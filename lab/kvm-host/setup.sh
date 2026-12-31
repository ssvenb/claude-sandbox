# In the emulated host, as root: Docker (its newest for trixie; 29.10.2 as run) and Sysbox 0.7.2, by its checksum.
set -ex
export DEBIAN_FRONTEND=noninteractive
echo 'man-db man-db/auto-update boolean false' | debconf-set-selections
install -m0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian trixie stable" > /etc/apt/sources.list.d/docker.list
curl -fsSL -o /tmp/sysbox.deb https://github.com/nestybox/sysbox/releases/download/v0.7.2/sysbox-ce_0.7.2.linux_amd64.deb &
apt-get update -qq
wait
echo "50cde0e1124c2f028792ca66ab6b3949730ec38768dca1ef93d669802275ddd9  /tmp/sysbox.deb" | sha256sum -c
apt-get install -y -qq --no-install-recommends docker-ce docker-ce-cli containerd.io docker-compose-plugin docker-buildx-plugin iptables jq openssl git rsync fuse3 lsb-release /tmp/sysbox.deb
usermod -aG docker lab
docker info -f '{{.ServerVersion}} {{range $k, $v := .Runtimes}}{{$k}} {{end}}'
[ "$(systemd-detect-virt)" != qemu ] || { echo "options kvm_amd vgif=0" > /etc/modprobe.d/kvm.conf; rmmod kvm_amd; modprobe kvm_amd; }  # README.md, "Its crashes"
echo SETUP-DONE
