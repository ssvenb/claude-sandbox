#!/bin/sh
# Build-time install (root, during docker build): the recipes in $BUILD_TOOLS, then the project's
# Node ($BUILD_NODE, into /opt/node, which the image has on PATH) and the packages in
# $BUILD_TOOLS_APT / _NPM / _PIP. All are build args (see plugin.py and the Dockerfile's defaults).
# The sandbox's own Node is not this one: the Dockerfile copies it from the official image.
# The lists hold names validated on the host and are expanded unquoted; -f keeps ruff==0.6.* a name.
#
#   install.sh [tools | extras]
#
# The image build runs it in two layers: `tools` (the recipes, heavy and shared by most projects) before every other plugin's install
# (install-first.sh), `extras` (the Node and the packages, the project's own) after them (install-last.sh). With neither, both.
set -euf
phase=${1:-all}
case "$phase" in all | tools | extras) ;; *) echo "project-setup: no phase '$phase' (tools, extras)" >&2; exit 2 ;; esac

apt_install() {
  apt-get update
  apt-get install -y --no-install-recommends "$@"
  rm -rf /var/lib/apt/lists/*
}

# An official Node.js release, checked against its SHASUMS256.txt, into $2 (replacing what it
# held). $1 is a major ("22": its latest release) or an exact release ("22.13.0"). NODE_DIST (a
# mirror; default nodejs.org) and NODE_ARCH (default: this machine's) are for tests.
install_node() {
  _n_version=$1 _n_dir=$2
  # grep -x matches line by line, so a version with a newline in it is none.
  case "$_n_version" in *"
"*) _n_version="" ;; esac
  if printf '%s' "$_n_version" | grep -Eqx '[0-9]+'; then
    _n_release="latest-v$_n_version.x"
  elif printf '%s' "$_n_version" | grep -Eqx '[0-9]+\.[0-9]+\.[0-9]+'; then
    _n_release="v$_n_version"
  else
    echo "project-setup: give a Node major (22) or an exact release (22.13.0), not '$1'" >&2
    return 2
  fi
  _n_arch=${NODE_ARCH:-}
  if [ -z "$_n_arch" ]; then
    case "$(uname -m)" in
      x86_64) _n_arch=x64 ;;
      aarch64 | arm64) _n_arch=arm64 ;;
      armv7l | ppc64le | s390x) _n_arch=$(uname -m) ;;
      *) echo "project-setup: no Node build for $(uname -m)" >&2; return 1 ;;
    esac
  fi
  _n_url="${NODE_DIST:-https://nodejs.org/dist}/$_n_release"
  _n_tmp=$(mktemp -d)
  if ! curl -fsSL "$_n_url/SHASUMS256.txt" -o "$_n_tmp/SHASUMS256.txt"; then
    echo "project-setup: no Node release $_n_version at $_n_url" >&2; rm -rf "$_n_tmp"; return 1
  fi
  _n_tarball=$(sed -n "s/^[0-9a-f]\{64\}  \(node-v[0-9.]*-linux-$_n_arch\.tar\.gz\)$/\1/p" "$_n_tmp/SHASUMS256.txt" | head -n 1)
  if [ -z "$_n_tarball" ]; then
    echo "project-setup: Node $_n_version has no build for linux-$_n_arch" >&2; rm -rf "$_n_tmp"; return 1
  fi
  curl -fsSL "$_n_url/$_n_tarball" -o "$_n_tmp/$_n_tarball"
  if ! (cd "$_n_tmp" && grep "  $_n_tarball\$" SHASUMS256.txt | sha256sum -c - >/dev/null); then
    echo "project-setup: $_n_tarball does not match its checksum" >&2; rm -rf "$_n_tmp"; return 1
  fi
  rm -rf "$_n_dir"
  mkdir -p "$_n_dir"
  tar -xzf "$_n_tmp/$_n_tarball" --strip-components=1 --no-same-owner -C "$_n_dir"
  rm -rf "$_n_tmp"
  echo "🔧 project-setup: node $("$_n_dir/bin/node" --version) in $_n_dir"
}

if [ "$phase" != extras ]; then
for tool in ${BUILD_TOOLS:-}; do
  echo "🔧 project-setup: $tool"
  case "$tool" in
    python-pip) apt_install python3-pip python3-venv ;;
    terraform)
      curl -fsSL https://apt.releases.hashicorp.com/gpg \
        | gpg --dearmor -o /usr/share/keyrings/hashicorp-archive-keyring.gpg
      echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/hashicorp-archive-keyring.gpg] https://apt.releases.hashicorp.com $(. /etc/os-release && echo "$VERSION_CODENAME") main" \
        > /etc/apt/sources.list.d/hashicorp.list
      apt_install terraform ;;
    # Debian has no package; the PyPI wheel is one static binary.
    ruff)
      command -v pip3 >/dev/null || apt_install python3-pip
      pip3 install --no-cache-dir --break-system-packages ruff ;;
    # Docker has no user namespaces for Chromium's sandbox and a 64 MB /dev/shm, so the Debian
    # wrapper always adds the flags that work around both. root-init.sh points Puppeteer at it.
    chromium)
      apt_install chromium fonts-liberation
      echo 'export CHROMIUM_FLAGS="$CHROMIUM_FLAGS --no-sandbox --disable-dev-shm-usage"' \
        > /etc/chromium.d/sandbox ;;
    # Playwright's own Chromium, because a project's @playwright/test only runs the exact build it
    # pins. Shared path, owned by node so a project pinning another release can install its build too.
    # Fetched with the sandbox's own npx: the project may have no Node.
    playwright)
      PATH="/opt/sandbox-node/bin:$PATH" PLAYWRIGHT_BROWSERS_PATH=/ms-playwright npx -y playwright@latest install --with-deps chromium
      chown -R node:node /ms-playwright
      rm -rf /var/lib/apt/lists/* /root/.npm ;;
    *) echo "Unknown build tool: $tool" >&2; exit 1 ;;
  esac
done
fi
[ "$phase" != tools ] || exit 0

# PROJECT_NODE_DIR is for tests; the Dockerfile puts /opt/node/bin on PATH.
if [ -n "${BUILD_NODE:-}" ]; then
  install_node "$BUILD_NODE" "${PROJECT_NODE_DIR:-/opt/node}"
fi

# shellcheck disable=SC2086  # package names, validated on the host
[ -z "${BUILD_TOOLS_APT:-}" ] || apt_install $BUILD_TOOLS_APT
# shellcheck disable=SC2086
[ -z "${BUILD_TOOLS_NPM:-}" ] || { npm install -g $BUILD_TOOLS_NPM && rm -rf /root/.npm; }
if [ -n "${BUILD_TOOLS_PIP:-}" ]; then
  command -v pip3 >/dev/null || apt_install python3-pip
  # PEP 668: Debian's python is externally managed, but this is a throwaway image.
  # --ignore-installed: pip cannot uninstall apt's packages (no RECORD file), so a dependency
  # apt already has (packaging, for poetry) goes into /usr/local beside it, which wins on sys.path.
  # shellcheck disable=SC2086
  pip3 install --no-cache-dir --break-system-packages --ignore-installed $BUILD_TOOLS_PIP
fi
