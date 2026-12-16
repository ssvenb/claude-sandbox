# shellcheck shell=sh
# Root stage: bring each VPN service the host set up up before the agent starts (VPN_SERVICES, the
# types listed in .plugins["vpn"].services), each on its own, so one that fails to connect leaves
# the others connected (VPN-02). Creating tunnels and routes needs root.

for _vpn_service in ${VPN_SERVICES:-}; do
  case "$_vpn_service" in
    # shellcheck source=plugins/vpn/container/netbird-root.sh
    netbird) . "$PLUGIN_DIR/container/netbird-root.sh" ;;
    # shellcheck source=plugins/vpn/container/anyconnect-root.sh
    anyconnect) . "$PLUGIN_DIR/container/anyconnect-root.sh" ;;
  esac
done
unset _vpn_service
