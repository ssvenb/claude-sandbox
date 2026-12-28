# shellcheck shell=sh
# Root stage: bring each VPN service the host set up up before the agent starts (VPN_SERVICES, the
# types listed in .plugins["vpn"].services), each on its own, so one that fails to connect leaves
# the others connected (VPN-02). Creating tunnels and routes needs root.

# The networks the container is on stay its own whatever a VPN routes: the services it calls are there
# (NET-02). They are looked up in a table of their own, before every other and before NetBird's (rules 105 and 110).
if [ -n "${VPN_SERVICES:-}" ]; then
  # shellcheck disable=SC2086  # a route is words
  { ip -4 route show proto kernel scope link | while read -r _vpn_net; do ip -4 route replace $_vpn_net table 4213 || exit 1; done \
    && ip -4 rule add priority 90 lookup 4213; } || warn "vpn: the container's own networks could not be kept out of the VPN's routes"
fi

for _vpn_service in ${VPN_SERVICES:-}; do
  case "$_vpn_service" in
    # shellcheck source=plugins/vpn/container/netbird-root.sh
    netbird) . "$PLUGIN_DIR/container/netbird-root.sh" ;;
    # shellcheck source=plugins/vpn/container/anyconnect-root.sh
    anyconnect) . "$PLUGIN_DIR/container/anyconnect-root.sh" ;;
  esac
done
unset _vpn_service
