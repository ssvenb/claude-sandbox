#!/usr/bin/env bash
# The web driver's install hook (ARCHITECTURE.md, "Anatomy of a driver"): install.sh runs it as you,
# after the uv environment, before it links claude-sandbox-web and registers its unit. It builds the
# pages the server hands out (web/, React built with npm, into web/dist), with Node 20.19+ (what Vite
# needs: web/package.json's engines), which it installs into ~/.local/node where --yes allows it.
#
# From install.sh: SANDBOX (the checkout), INSTALL_YES (1 with --yes), and this driver's flags
# (DRIVER_FLAG_BIND), which its unit takes from the manifest, not from here.
set -euo pipefail

here=${SANDBOX:?install.sh runs this, with SANDBOX set}
NODE_MIN=20.19

ok()   { printf '  ✓ %s\n' "$*"; }
warn() { printf '⚠️  setup.sh: %s\n' "$*" >&2; }
die()  { printf '❌ setup.sh: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
confirm() {
  [ "${INSTALL_YES:-0}" = 1 ] && return 0
  [ -t 0 ] || return 1
  local answer
  read -r -p "  $1 [y/N] " answer
  case "$answer" in y|Y|yes|Yes) return 0 ;; *) return 1 ;; esac
}

if ! have node && [ -n "${SHELL:-}" ]; then
  # Run from a service or cron, PATH lacks what the user's shell rc adds (nvm, fnm, volta): take that PATH.
  rc_path=$("$SHELL" -ic 'printf "\n%s" "$PATH"' </dev/null 2>/dev/null | tail -n1) && [ -n "$rc_path" ] && export PATH="$rc_path"
fi
node_ok=0
have node && node_ok=$(node -p "const [a, b] = process.versions.node.split('.').map(Number), [x, y] = '$NODE_MIN'.split('.').map(Number); a > x || (a === x && b >= y) ? 1 : 0" 2>/dev/null || echo 0)
if { ! have npm || [ "$node_ok" != 1 ]; } \
  && confirm "Node $NODE_MIN+ with npm is missing. Install the current Node 22 from nodejs.org into ~/.local/node?"; then
  os=$(uname -s | tr '[:upper:]' '[:lower:]') arch=$(uname -m)
  case "$arch" in x86_64) arch=x64 ;; aarch64) arch=arm64 ;; esac
  dist=https://nodejs.org/dist/latest-v22.x
  download=$(mktemp -d) && trap 'rm -rf "$download"' EXIT
  curl -fsSL "$dist/SHASUMS256.txt" >"$download/SHASUMS256.txt"
  read -r sum tarball < <(awk -v end="-$os-$arch.tar.gz" '$2 ~ end"$" {print $1, $2; exit}' "$download/SHASUMS256.txt") || true
  [ -n "${tarball:-}" ] || die "nodejs.org has no Node 22 for $os-$arch: install Node $NODE_MIN+ yourself."
  curl -fsSL "$dist/$tarball" >"$download/node.tar.gz"
  # Unpacked only where it is the file nodejs.org lists (SEC-78).
  if have sha256sum; then got=$(sha256sum "$download/node.tar.gz"); else got=$(shasum -a 256 "$download/node.tar.gz"); fi
  [ "${got%% *}" = "$sum" ] || die "$tarball does not match its SHA-256 in $dist/SHASUMS256.txt: not installed."
  rm -rf "$HOME/.local/node" && mkdir -p "$HOME/.local/node" "$HOME/.local/bin"
  tar -xzf "$download/node.tar.gz" --strip-components=1 -C "$HOME/.local/node"
  ln -sfn "$HOME/.local/node/bin/node" "$HOME/.local/node/bin/npm" "$HOME/.local/node/bin/npx" "$HOME/.local/bin/"
  export PATH="$HOME/.local/bin:$PATH"
  have node && node_ok=1
fi
if ! have npm || [ "$node_ok" != 1 ]; then
  if have node; then found="node $(node --version) is too old"; else found="node is missing"; fi
  # Distribution packages are often older than that, so say where a current one comes from.
  die "$found: building the web UI needs Node $NODE_MIN or later, with npm.
   Install it (https://nodejs.org/en/download, or your package manager's nodejs + npm if recent enough)
   and run ./install.sh again — or pass --skip web to install without the web UI."
fi
ok "node $(node --version), npm $(npm --version)"
(cd "$here/web" && npm ci --no-audit --no-fund && npm run build)
ok "built: $here/web/dist"
