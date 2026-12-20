#!/bin/sh
# (b) nss_wrapper: a passwd and group of its own under a writable dir, preloaded; /etc stays read-only.
d=$(mktemp -d)
{ cat /etc/passwd; echo "user:x:$(id -u):$(id -g)::$HOME:/bin/sh"; } > $d/passwd
{ cat /etc/group; echo "user:x:$(id -g):"; } > $d/group
export LD_PRELOAD=libnss_wrapper.so NSS_WRAPPER_PASSWD=$d/passwd NSS_WRAPPER_GROUP=$d/group
exec "$@"
