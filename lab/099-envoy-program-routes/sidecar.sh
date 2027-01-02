#!/bin/sh
# VPN-client stand-in. Listens per (host,port) and forwards to the real host reachable only on its side (the vpn network).
set -e
socat TCP-LISTEN:4431,fork,reuseaddr TCP:web1.internal:443 &
socat TCP-LISTEN:4432,fork,reuseaddr TCP:web2.internal:443 &
socat TCP-LISTEN:5432,fork,reuseaddr TCP:db.internal:5432 &
socat TCP-LISTEN:22,fork,reuseaddr TCP:ssh.internal:22 &
echo "sidecar up" >&2; wait
