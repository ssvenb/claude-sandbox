#!/bin/sh
# Build-time install (root, during docker build): what each kind in $TOKEN_AUTH_KINDS (a build arg
# plugin.py hands over; the Dockerfile's default is every kind) needs in the image, from its own
# <kind>/install.sh. github-app needs nothing here: what the container does with GitHub tokens
# (gh, git) is up to the plugin that asks for them.
set -eu

for kind in ${TOKEN_AUTH_KINDS:-}; do
  case $kind in
    github-app) ;;
    gcp-service-account) echo "🔑 token-auth: $kind"; sh "$(dirname "$0")/$kind/install.sh" ;;
    *) echo "token-auth: unknown kind '$kind'" >&2; exit 1 ;;
  esac
done
