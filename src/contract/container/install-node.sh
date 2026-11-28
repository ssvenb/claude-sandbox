#!/bin/sh
# Build-time (root, during docker build): install an official Node.js release into a directory of
# its own, checked against the release's SHASUMS256.txt.
#
#   install-node.sh VERSION DIR
#
# VERSION is a major ("22": its latest release) or an exact release ("22.13.0"). DIR receives the
# release's bin/, lib/ (npm, npx and corepack included) and the rest, replacing what it held.
# The Dockerfile installs the sandbox's own Node with it (/opt/sandbox-node, off the agent's PATH)
# and project-setup the project's (/opt/node, on it).
#
# NODE_DIST (default https://nodejs.org/dist) and NODE_ARCH (default: this machine's) are for a
# mirror and for tests.
set -eu

[ $# = 2 ] || { echo "usage: install-node.sh VERSION DIR" >&2; exit 2; }
version=$1 dir=$2
# grep -x matches line by line, so a version with a newline in it is none.
one_line=$version
case "$version" in *"
"*) one_line="" ;; esac
if printf '%s' "$one_line" | grep -Eqx '[0-9]+'; then
  release="latest-v$version.x"
elif printf '%s' "$one_line" | grep -Eqx '[0-9]+\.[0-9]+\.[0-9]+'; then
  release="v$version"
else
  echo "install-node.sh: give a Node major (22) or an exact release (22.13.0), not '$version'" >&2
  exit 2
fi

arch=${NODE_ARCH:-}
if [ -z "$arch" ]; then
  case "$(uname -m)" in
    x86_64) arch=x64 ;;
    aarch64 | arm64) arch=arm64 ;;
    armv7l) arch=armv7l ;;
    ppc64le) arch=ppc64le ;;
    s390x) arch=s390x ;;
    *) echo "install-node.sh: no Node build for $(uname -m)" >&2; exit 1 ;;
  esac
fi

url="${NODE_DIST:-https://nodejs.org/dist}/$release"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

curl -fsSL "$url/SHASUMS256.txt" -o "$tmp/SHASUMS256.txt" \
  || { echo "install-node.sh: no Node release $version at $url" >&2; exit 1; }
tarball=$(sed -n "s/^[0-9a-f]\{64\}  \(node-v[0-9.]*-linux-$arch\.tar\.gz\)$/\1/p" "$tmp/SHASUMS256.txt" | head -n 1)
[ -n "$tarball" ] || { echo "install-node.sh: Node $version has no build for linux-$arch" >&2; exit 1; }

curl -fsSL "$url/$tarball" -o "$tmp/$tarball"
(cd "$tmp" && grep "  $tarball\$" SHASUMS256.txt | sha256sum -c - >/dev/null) \
  || { echo "install-node.sh: $tarball does not match its checksum" >&2; exit 1; }

rm -rf "$dir"
mkdir -p "$dir"
tar -xzf "$tmp/$tarball" --strip-components=1 --no-same-owner -C "$dir"
echo "📦 node $("$dir/bin/node" --version) in $dir"
