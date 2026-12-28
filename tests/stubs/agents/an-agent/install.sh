#!/bin/sh
# Build-time install: a program of its name.
set -eu
printf '#!/bin/sh\ncase "${1:-}" in signed-in) test -s "$HOME/.an-agent/login.json" ;; *) printf "%%s\\n" "$*" ;; esac\n' >/usr/local/bin/an-agent
chmod 755 /usr/local/bin/an-agent
