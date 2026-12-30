#!/bin/bash
# Builds `kvmlab-base` (image/Dockerfile) with the host's Docker; Debian's cloud image by its dated folder and checksum.
set -eu
C=$(mktemp -d); trap 'rm -rf "$C"' EXIT; cp "$(dirname "$0")"/image/* "$C"
curl -fsSL -o "$C/debian.qcow2" https://cloud.debian.org/images/cloud/trixie/20261217-2695/debian-13-genericcloud-amd64-20261217-2695.qcow2
echo "95353a3ba8480eb3560ccbb6cff82738d9d0fb066cc30fff9ce8d6978468f8cb82d5b935b8f150d3f481f33dba62be6b2236e7a79111e33569762269867a2e42  $C/debian.qcow2" | sha512sum -c -
sudo docker build -t kvmlab-base "$C"
