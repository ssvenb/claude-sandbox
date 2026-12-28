# shellcheck shell=sh
# Root stage: the directory its tool writes to.
install -d -o "$(id -u node)" "${A_PLUGIN_PLACE:-/var/lib/a-plugin}"
