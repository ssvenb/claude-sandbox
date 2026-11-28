# shellcheck shell=bash
# Web stage: with a github-app token, the project's pull requests and issues (github-app/web.sh).

[ -n "${GH_AUTH:-}" ] || return 0
# shellcheck source=plugins/token-auth/github-app/web.sh
. "$PLUGIN_DIR/github-app/web.sh"
