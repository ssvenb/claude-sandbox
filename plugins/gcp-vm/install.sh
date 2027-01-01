#!/bin/sh
# Build-time install (root): the ssh client `ssh gcp` runs, and `gcp` on PATH (/opt/plugins lands
# later in the build; bin/gcp needs only the image's python3).
set -eu
ln -sf /opt/plugins/gcp-vm/bin/gcp /usr/local/bin/gcp
command -v ssh >/dev/null 2>&1 && exit 0
apt-get update
apt-get install -y --no-install-recommends openssh-client
rm -rf /var/lib/apt/lists/*
